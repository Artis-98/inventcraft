"""The application shell: ribbon, model browser, viewport, status bar."""

from __future__ import annotations

import json
import copy
import math
import os
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple  # noqa: F401

from PySide6 import QtCore, QtGui, QtWidgets

from .. import APP_NAME, __version__
from ..core import fileformat, fileio, kernel, prefs
from ..core import assembly as assembly_core
from ..core.materials import Appearance
from ..core.assembly import AssemblyDocument
from ..core.cam import CamDocument
from ..core.constraints3d import MATE
from ..core.derive import DeriveFeature
from ..core.document import FILE_EXTENSION, Document, RebuildReport
from ..core.features import (
    ChamferFeature, ExtrudeFeature, Feature, FilletFeature, HoleFeature,
    ImportFeature, LoftFeature, MirrorFeature, MoveFeature, PatternFeature,
    DirectEditFeature, DeleteBodyFeature,
    PrimitiveFeature, RevolveFeature, ShellFeature, SketchFeature,
    ShaftFeature, TeardropFeature,
    SweepFeature, WorkPlaneFeature, plane_from_face, CodeFeature,
    CoilFeature,
    UCSFeature, WorkAxisFeature, SplitFeature, CombineFeature, EmbossFeature,
    SheetFaceFeature,
    FlangeFeature, HemFeature, FoldFeature, ContourFlangeFeature,
    CornerSeamFeature, ThreadFeature,
)
from ..core.naming import RefSet, ShapeRef
from ..core.sketch import STANDARD_PLANES, Sketch, SketchPlane
from . import dialogs, icons, section_ui
from ..core.facedraft import FaceDraftFeature
from ..core.meshconvert import ConvertMeshFeature
from ..core.mold import CoreCavityFeature
from . import doctabs, i18n, session, updater
from .assembly_browser import AssemblyBrowserPanel
from ..core import rules as core_rules
from ..core import document as core_document
from ..core import ahead as core_ahead
from ..core import mesh as mesh_core
from ..core import hanglog, sections, stepimport, undostep, unsaved, workers
from .rules_ui import CODE_STARTER, RulesPanel, open_form
from .assembly_ui import AssemblyController
from .browser import ModelBrowser
from .cam_ui import CamController
from .drawing_ui import DrawingController
from .sheet_canvas import SheetCanvas
from .materials_ui import MaterialBar, MaterialBrowser
from .panels import (
    DocumentProperties, ParametersDialog, PropertiesPanel,
    SpaceMouseDialog,
)
from .ribbon import Ribbon
from .sketcher import SketchEditor, sketch_corners
from .startpage import StartPage
from .spacemouse import SpaceMouse, SpaceMouseSettings
from . import frame as _frame


class _Follow(QtCore.QObject):
    """Calls back whenever a widget is resized or moved."""

    def __init__(self, widget, callback) -> None:
        super().__init__(widget)
        self._callback = callback
        widget.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QtCore.QEvent.Resize, QtCore.QEvent.Move):
            self._callback()
        return False


def _perpendicular(n):
    """Some unit direction square to n, for laying a sheet out on it."""
    a = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    v = (n[1] * a[2] - n[2] * a[1], n[2] * a[0] - n[0] * a[2],
         n[0] * a[1] - n[1] * a[0])
    length = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / length for c in v)


from .measure import MeasureDialog
from .theme import C, stylesheet
from .viewport import Viewport
from ..core.drawing import beside, paired

# File menu: a drawing made from the model in front
FROM_PART = "Create Drawing from Part"
FROM_ASSEMBLY = "Create Drawing from Assembly"

TAB_MODEL = "3D Model"
TAB_SKETCH = "Sketch"
# the 3D sketch's own, while one is being drawn
TAB_SKETCH3D = "3D Sketch"
# shown beside 3D Model once a part is converted to sheet metal
TAB_SHEET = "Sheet Metal"
# the flat pattern's own tab, while it is being edited
TAB_FLAT = "Flat Pattern"
TAB_ASSEMBLE = "Assemble"
# the exploded views and the manual, out of the crowded Assemble tab
TAB_EXPLODE = "Explode"
# frames, pipes and what is made from them
TAB_FRAME = "Frame"
TAB_DESIGN = "Design"
# features for making a part: printing, clips, joints, out of Manage
TAB_PRINT = "Fabricate"
TAB_CAM = "CAM"
TAB_DRAWING = "Place Views"
TAB_ANNOTATE = "Annotate"
# the part's own Annotate tab, dimensions and notes on the model: a key of
# its own, since the drawing's tab is called Annotate as well
TAB_MODEL_ANNOTATE = "Annotate Model"
TAB_DRAWING_TOOLS = "Tools"
# the drawing's Manage tab, as Inventor's: Update, the styles, the rules
TAB_DRAWING_MANAGE = "Manage Drawing"
# the part's and the assembly's Tools tab, as Inventor's: measuring and the
# options; a key of its own, since the drawing's is called Tools as well
TAB_TOOLS = "Tools Model"
TAB_INSPECT = "Inspect"
TAB_MANAGE = "Manage"
# an assembly's own Manage tab: the parts list, parameters, options and
# Save and Replace, out of the Assemble tab; it reads "Manage" too
TAB_ASM_MANAGE = "Manage Assembly"
# an assembly's own 3D Model tab, sketches and features of the assembly
# itself (GitHub #56); it reads "3D Model" as the part's does
TAB_ASM_MODEL = "Assembly Model"
TAB_VIEW = "View"
# what Inventor keeps under Environments, and Studio's own tab while in it
TAB_ENVIRONMENTS = "Environments"
TAB_STUDIO = "Studio"
TAB_SIMULATION = "Simulation"
TAB_AIRFLOW = "Airflow"
TAB_MOTION = "Motion"
# Inventor's: what goes to and fro with other people
TAB_COLLABORATE = "Collaborate"
# what plugins add: a panel per plugin with its builders
TAB_PLUGINS = "Plugins"

# which ribbon tabs belong to which kind of document
# in Inventor's order, ours among them where they belong
PART_TABS = (TAB_MODEL, TAB_PRINT, TAB_MODEL_ANNOTATE, TAB_INSPECT,
             TAB_TOOLS, TAB_MANAGE, TAB_VIEW, TAB_ENVIRONMENTS, TAB_PLUGINS,
             TAB_COLLABORATE)
ASSEMBLY_TABS = (TAB_ASSEMBLE, TAB_DESIGN, TAB_ASM_MODEL, TAB_FRAME,
                 TAB_EXPLODE, TAB_INSPECT, TAB_TOOLS, TAB_ASM_MANAGE,
                 TAB_VIEW, TAB_ENVIRONMENTS, TAB_PLUGINS, TAB_COLLABORATE)
CAM_TABS = (TAB_CAM, TAB_INSPECT, TAB_VIEW)
DRAWING_TABS = (TAB_DRAWING, TAB_ANNOTATE, TAB_DRAWING_TOOLS,
                TAB_DRAWING_MANAGE)
ALL_TABS = (TAB_MODEL, TAB_PRINT, TAB_ASSEMBLE, TAB_ASM_MODEL, TAB_EXPLODE,
            TAB_FRAME,
            TAB_DESIGN, TAB_CAM, TAB_DRAWING,
            TAB_ANNOTATE, TAB_DRAWING_TOOLS, TAB_DRAWING_MANAGE,
            TAB_MODEL_ANNOTATE,
            TAB_INSPECT,
            TAB_TOOLS,
            TAB_MANAGE,
            TAB_ASM_MANAGE,
            TAB_PLUGINS,
            TAB_VIEW,
            TAB_ENVIRONMENTS,
            TAB_COLLABORATE)



# What sits behind the Rectangle button: the same list Inventor shows, in
# the same order, titles and all.
SKETCH_OPTIONS = [
    ("sketch", "sketch", "Start", "2D Sketch", "Start 2D Sketch",
     "On a plane or a flat face (S)"),
    ("sketch3d", "sketch3d", "Start", "3D Sketch", "Start 3D Sketch",
     "Lines, bends and splines in space"),
]

PLACE_OPTIONS = [
    ("place", "place", "Place", "Component (P)"),
    ("origin", "place", "Place Grounded", "at Origin"),
    ("library", "library", "Place from", "Library"),
]

RECT_OPTIONS = [
    ("rect", "rect", "Rectangle", "Two Point"),
    ("rect3", "rect3", "Rectangle", "Three Point"),
    ("rect_centre", "rect_centre", "Rectangle", "Two Point Center"),
    ("rect3_centre", "rect3_centre", "Rectangle", "Three Point Center"),
    ("slot", "slot", "Slot", "Center to Center"),
    ("slot_overall", "slot_overall", "Slot", "Overall"),
    ("slot_centre", "slot_centre", "Slot", "Center Point"),
    ("slot_arc3", "slot_arc3", "Slot", "Three Point Arc"),
    ("slot_arc_centre", "slot_arc_centre", "Slot", "Center Point Arc"),
    ("polygon", "polygon", "Polygon", "Polygon"),
]


# Inventor's circles and arcs, behind one drop-down each (suggestion #454)
CIRCLE_OPTIONS = [
    ("circle", "circle", "Circle", "Center Point"),
    ("circle_3pt", "circle", "Circle", "Three Point"),
    ("circle_2pt", "circle", "Circle", "Two Point"),
    ("circle_tangent", "circle", "Circle", "Tangent"),
    ("circle_ttr", "circle", "Circle", "Tangent Tangent Radius"),
    ("ellipse", "ellipse", "Ellipse", ""),
]
LINE_OPTIONS = [
    ("line", "line", "Line", ""),
    ("spline", "spline", "Spline", "Through Points"),
]
ARC_OPTIONS = [
    ("arc", "arc", "Arc", "Center Point"),
    ("arc_3pt", "arc", "Arc", "Three Point"),
    ("arc_tangent", "arc", "Arc", "Tangent"),
]


class _Pages(QtWidgets.QStackedWidget):
    """Pages that need the room of the one in front, not of the widest: the
    start page, out of sight, kept a drawing window from being narrowed."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(lambda _=0: self.updateGeometry())

    def minimumSizeHint(self) -> QtCore.QSize:           # noqa: N802
        page = self.currentWidget()
        if page is None:
            return super().minimumSizeHint()
        return page.minimumSizeHint().expandedTo(page.minimumSize())


class _Relay(QtCore.QObject):
    """Carries "the worker is done" from its thread to the window's."""

    done = QtCore.Signal()


class _QuickLooks(QtCore.QObject):
    """The quick looks at one rebuild, drawn when the last of them is in
    if the exact rebuild is not in yet."""

    arrived = QtCore.Signal()

    def __init__(self, window, document, exact) -> None:
        super().__init__(window)
        self.window = window
        self.document = document
        self.exact = exact
        self.requests: List[Dict] = []
        self.futures: List = []
        self.shown = False
        self.over = False
        self.arrived.connect(self._arrived, QtCore.Qt.QueuedConnection)

    def add(self, request, future) -> None:
        self.requests.append(request)
        self.futures.append(future)
        future.add_done_callback(lambda _f: self.arrived.emit())

    def _arrived(self) -> None:
        if self.over or self.shown or self.exact.done() \
            or not all(f.done() for f in self.futures):
            return
        try:
            results = [f.result() for f in self.futures]
            shape = self.document.preview_shape(results, self.requests)
        except Exception:
            return
        if shape is None or self.window.document is not self.document:
            return
        self.shown = True
        try:
            self.window.viewport.set_shape(
                shape, keep_camera=True,
                appearance=self.document.material_appearance)
        except Exception:
            pass

    def finish(self) -> None:
        """The exact rebuild is in: anything still to come is thrown away,
        files and all."""
        self.over = True
        for future in self.futures:
            def drop(done) -> None:
                try:
                    pack = done.result().get("pack")
                    if pack and os.path.exists(pack):
                        os.remove(pack)
                except Exception:
                    pass
            if future.done():
                if not self.shown:
                    drop(future)
            else:
                future.add_done_callback(drop)


class _EscapeAnywhere(QtCore.QObject):
    """Esc cancels the operation in progress, wherever the focus is.

    The view handles Esc itself, but only while it has the keyboard; one
    click in the tree or on a ribbon drop-down took the focus away and Esc
    then did nothing at all, which reads as the command being stuck. A key
    meant for typing still goes to the field it was typed in, and a dialog
    of its own keeps its own Esc.
    """

    TYPING = (QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox,
              QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit,
              QtWidgets.QComboBox)

    def __init__(self, window, viewport) -> None:
        super().__init__(window)
        self.window = window
        self.viewport = viewport

    def eventFilter(self, obj, event) -> bool:
        if (event.type() != QtCore.QEvent.KeyPress
                or event.key() != QtCore.Qt.Key_Escape
                or event.modifiers() != QtCore.Qt.NoModifier):
            return False
        # with the window not active nothing has the focus, and the key went
        # straight to whatever it was sent to
        focus = QtWidgets.QApplication.focusWidget() or obj
        if not isinstance(focus, QtWidgets.QWidget) or obj is not focus:
            return False
        if focus.window() is not self.window:
            return False
        if focus is self.viewport or self.viewport.isAncestorOf(focus):
            return False
        # A field of the window's own keeps its Esc, unless a feature or
        # constraint dialog is open: then Esc is for the dialog, wherever
        # the keyboard happens to be, even with the dialog out of sight.
        if isinstance(focus, self.TYPING) and not self._dialog_open():
            return False
        if (isinstance(focus, QtWidgets.QAbstractItemView)
                and focus.state() == QtWidgets.QAbstractItemView.EditingState):
            return False
        self.viewport.escape_pressed.emit()
        return True

    def _dialog_open(self) -> bool:
        window = self.window
        return any(dialog is not None for dialog in (
            getattr(window, "_active_dialog", None),
            getattr(getattr(window, "assembly_ui", None), "dialog", None),
            getattr(getattr(window, "cam_ui", None), "dialog", None)))


class _HoldInput(QtCore.QObject):
    """While a worker rebuilds: the view navigates, forms slide, the rest waits.

    Mouse buttons, keys and context menus meant for anything else are held
    back, because they could change the model the worker is building. The
    view keeps its middle and right buttons and the wheel, which only move
    the camera; its left button, which selects, waits with the rest.
    Anything marked inventcraft_live, an icLogic form, keeps all of its input.

    So does a question, and a window that opens during the wait and has to
    be answered before anything else. Held back, it could not even be
    closed, and the wait under it cannot end before it is: clicks went
    nowhere for good, long after the worker had answered.
    """

    LONG = 20.0         # seconds of holding clicks back that go in the log

    BLOCKED = (
        QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonRelease,
        QtCore.QEvent.MouseButtonDblClick, QtCore.QEvent.KeyPress,
        QtCore.QEvent.KeyRelease, QtCore.QEvent.ShortcutOverride,
        QtCore.QEvent.Shortcut, QtCore.QEvent.ContextMenu,
        QtCore.QEvent.Drop, QtCore.QEvent.Close,
    )

    def __init__(self, viewport) -> None:
        super().__init__()
        self.viewport = viewport
        self._since = time.monotonic()
        self._noted = False
        # open before the wait, and what it is about may be the model
        self._before = [w for w in QtWidgets.QApplication.topLevelWidgets()
                        if w.isVisible() and w.isModal()]

    def _live(self, widget) -> bool:
        while widget is not None:
            if widget.property("inventcraft_live") \
                    or isinstance(widget, QtWidgets.QMessageBox):
                return True
            if widget.isWindow() and widget.isModal() \
                    and not any(widget is w for w in self._before):
                return True
            widget = widget.parentWidget() if isinstance(
                widget, QtWidgets.QWidget) else None
        return False

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind not in self.BLOCKED:
            return False
        if kind == QtCore.QEvent.Close:
            # the system's window comes first, then the widget in it
            widget = obj if isinstance(obj, QtWidgets.QWidget) else next(
                (w for w in QtWidgets.QApplication.topLevelWidgets()
                 if w.windowHandle() is obj), None)
            if self._live(widget):
                return False
            self._held()
            event.ignore()
            return True
        if not isinstance(obj, QtWidgets.QWidget):
            return False
        if self._live(obj):
            return False
        if obj is self.viewport and kind in (
                QtCore.QEvent.MouseButtonPress,
                QtCore.QEvent.MouseButtonRelease):
            return event.button() == QtCore.Qt.LeftButton
        if kind == QtCore.QEvent.MouseButtonPress:
            self._held()
        return True

    def _held(self) -> None:
        """Somebody clicks, or closes, and nothing happens: after a while
        that is a hang to them, and is written down as one."""
        waited = time.monotonic() - self._since
        if waited > self.LONG and not self._noted:
            self._noted = True
            hanglog.note("a click was held back: waiting for a worker for "
                         "%d seconds" % waited)


class StatusLabel(QtWidgets.QLabel):
    """The status bar's words.  The colour of a warning goes with the
    warning: a later message that asks for none does not keep it."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self._said = 0          # messages since the colour was set
        self._over = False      # that message had its turn

    def setStyleSheet(self, style: str) -> None:
        self._said, self._over = 0, False
        super().setStyleSheet(style)

    def setText(self, text: str) -> None:
        if self._over and self.styleSheet():
            self.setStyleSheet("")
        self._said += 1
        super().setText(text)
        QtCore.QTimer.singleShot(0, self._turn_over)

    def _turn_over(self) -> None:
        self._over = self._said > 0


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        # the window's language, put on everything as it comes on screen
        i18n.install()
        self.document = Document()
        # set while an assembly or a CAM sheet is the open document; the part
        # document stays around untouched so nothing that reaches for it has
        # to be guarded
        self.assembly: Optional[AssemblyDocument] = None
        self.cam: Optional[CamDocument] = None
        # every file open at once, behind the tab strip along the bottom
        self.session = session.Session()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icons.app_icon())
        self.resize(1500, 940)
        # On Windows the quick access row is the title bar, as in Inventor;
        # INVENTCRAFT_NATIVE_TITLE=1 puts the system one back.  Elsewhere the
        # system's own stays: window managers differ too much to stand in
        # for them safely.
        self._custom_frame = (sys.platform == "win32"
                              and os.environ.get("INVENTCRAFT_NATIVE_TITLE") != "1")
        self._frame_applied = False

        self._active_dialog: Optional[dialogs.FeatureDialog] = None
        self.measure_dialog: Optional[MeasureDialog] = None
        self._sketch_feature_id: Optional[int] = None
        self._pending_plane_pick = False
        self._sketch_overlay_ids: List[int] = []
        self._plane_tool_active = False
        self._plane_base = None
        self._profile_dialog = None
        self._profile_regions: List[Dict[str, Any]] = []

        self.viewport = Viewport(self)
        self.viewport.body_colour_source = self._body_paint
        self.viewport.body_texture_source = self._body_textures
        self.editor = SketchEditor(self.viewport, self)
        # the puck's settings as they were last left, not the defaults
        # every time the application starts
        puck = SpaceMouseSettings()
        puck.load(prefs.prefs().spacemouse)
        self.spacemouse = SpaceMouse(puck, self)
        self.spacemouse_dialog: Optional[SpaceMouseDialog] = None
        self.assembly_ui = AssemblyController(self)
        from .work_options import PartWorkPick
        self.work_pick = PartWorkPick(self)
        from .asm_sketch_ui import AssemblySketching
        self.asm_sketch = AssemblySketching(self)
        from .annotate3d import ModelAnnotateTool
        self.model_annotate = ModelAnnotateTool(self)
        from .comments_ui import CommentTool
        self.comments = CommentTool(self)
        from .publish_ui import Publisher
        self.publisher = Publisher(self)
        self.cam_ui = CamController(self)
        # a sheet is paper, not a scene, so it gets its own canvas
        # beside the 3D viewport rather than being drawn through it
        self.sheet_canvas = SheetCanvas(self)
        self.drawing = None
        self.drawing_ui = DrawingController(self)

        self._build_ui()
        self._connect()

        self.viewport.ready.connect(self._on_viewport_ready)
        # A cold start is Home and nothing else, the way Inventor opens: an
        # empty part nobody asked for is a tab you have to close later.  The
        # ribbon still starts on the part layout, so it is in a known state
        # the moment a document arrives.
        self._set_workspace(fileformat.PART)
        self.show_start_page()

    # ==================================================================== UI

    def _build_ui(self) -> None:
        # The ribbon goes in the menu-widget slot so it spans the full window
        # width above the docks, the way Inventor lays its ribbon out.
        self.ribbon = Ribbon(self)
        self.ribbon.suggest_button.clicked.connect(self.send_feedback)
        self.ribbon.chat_button.clicked.connect(self.toggle_chat)
        # every command by name, typed: up in the title row's right, by
        # the window buttons, as Inventor has its search
        from .command_search import CommandSearch
        self._command_list = None
        self.command_search = CommandSearch(
            self._commands, self._command_usable,
            lambda text: self.status_message.setText(text))
        self.command_search.setFixedHeight(24)
        self.ribbon.add_title_right(self.command_search.arrow, 2)
        self.ribbon.add_title_right(self.command_search)
        self.command_search.keep_open(prefs.prefs().search_open)
        self.command_search.pinned.connect(self._search_pinned)
        self.ribbon.quick_menu_requested.connect(self._quick_menu)
        # anything sent while offline goes now, quietly
        from . import feedback
        QtCore.QTimer.singleShot(8000, feedback.flush_queue)
        self.setMenuWidget(self.ribbon)
        self.ribbon.show_window_buttons(self._custom_frame)
        self.ribbon.minimise_requested.connect(self.showMinimized)
        self.ribbon.maximise_requested.connect(self.toggle_maximised)
        self.ribbon.close_requested.connect(self.close)

        # the start page and the model view share the central area, with the
        # open-document tabs pinned under both - Inventor's layout, and the
        # reason every file lives in one window instead of its own copy of
        # the application
        self.start_page = StartPage(self)
        self.start_page.workspace_picked.connect(
            lambda name: self.set_trade(name))
        self.start_page.level_picked.connect(
            lambda name: self.set_level(name))
        self.stack = _Pages(self)
        self.stack.addWidget(self.start_page)
        self.stack.addWidget(self.viewport)
        self.stack.addWidget(self.sheet_canvas)

        self.doc_tabs = doctabs.DocumentTabs(self)
        # and this document's own buttons, in the corner of its view
        from .docbuttons import DocumentButtons
        self.doc_buttons = DocumentButtons(self.stack)
        self.doc_buttons.aside_requested.connect(
            lambda: self._tab_selected(doctabs.HOME))
        self.doc_buttons.close_requested.connect(
            lambda: self.close_entry(self.session.active))
        self.stack.currentChanged.connect(
            lambda _=0: self.doc_buttons.show_over(not self.on_start_page))

        self._closing_for_update = False
        self._closing = False       # the question about it is up
        self.updater = updater.UpdateController(self)
        # unsaved work, kept in case the program goes down
        from .recovery_ui import RecoveryController
        self.recovery = RecoveryController(self)
        self._star_watch = QtCore.QTimer(self)
        self._star_watch.timeout.connect(self._keep_star_right)
        self._star_watch.start(300)

        centre = QtWidgets.QWidget(self)
        layout = QtWidgets.QVBoxLayout(centre)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # the update banner sits above everything and is hidden until it
        # has something to say, so it costs no space the rest of the time
        layout.addWidget(self.updater.banner, 0)
        # news from IITEG: one notice at a start, in a bar under it
        from .news_ui import NewsBar, NewsController
        self.news_bar = NewsBar(centre)
        layout.addWidget(self.news_bar, 0)
        self.news = NewsController(self, self.ribbon.news_button,
                                   self.news_bar)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.doc_tabs, 0)
        self.setCentralWidget(centre)
        self.setAcceptDrops(True)       # parts, from the Explorer

        self.doc_tabs.document_selected.connect(self._tab_selected)
        self.doc_tabs.close_requested.connect(self.close_key)
        self.doc_tabs.save_requested.connect(self.save_key)
        self.doc_tabs.close_others_requested.connect(self.close_others)

        self.start_page.new_requested.connect(self._start_new)
        self.start_page.open_requested.connect(self.open_document)
        self.start_page.open_path_requested.connect(self.open_path)
        self.start_page.describe_requested.connect(self.describe_model)

        self._build_ribbon()
        self._build_docks()
        self._build_material_bar()
        self._place_tools()
        self._build_in_place_return()
        self._install_remote()
        # Warm the worker pool shortly after startup so the first heavy file
        # opened already has ready workers instead of falling back to the GUI
        # thread.
        QtCore.QTimer.singleShot(500, workers.warm)
        self._build_status_bar()
        # agents can drive the open documents when the user allows it:
        # nothing listens until Preferences > AI says so
        from .agent_bridge import AgentBridge
        self.agent_bridge = AgentBridge(self)
        self._build_shortcuts()
        self._escape_anywhere = _EscapeAnywhere(self, self.viewport)
        QtWidgets.QApplication.instance().installEventFilter(
            self._escape_anywhere)

    # -- ribbon -------------------------------------------------------------

    def _work_and_pattern(self, tab) -> None:
        """The Work Features and Pattern panels of a part's tab."""
        panel = tab.add_panel("Work Features")
        btn = panel.add_big("plane", "Plane",
                            "Click a flat face or datum plane and drag to "
                            "pull an offset work plane off it; the arrow "
                            "lists every way to make one")
        btn.clicked.connect(self.start_work_plane)
        self._work_menu(btn, "plane", self._part_work_option)
        btn = panel.add_big("axis", "Axis",
                            "A work axis: where two planes meet, an origin "
                            "axis, or along a selected straight edge or "
                            "round face. Revolve can turn about it.")
        btn.clicked.connect(self.start_work_axis)
        self._work_menu(btn, "axis", self._part_work_option)
        # a work point of the part's own (GitHub #59)
        btn = panel.add_big("point", "Point",
                            "A work point: on a corner or sketch point, "
                            "where planes or lines meet, at a round edge's "
                            "centre, or grounded at numbers")
        btn.clicked.connect(lambda: self._part_work_option("point",
                                                           "on_point"))
        self._work_menu(btn, "point", self._part_work_option)
        # Inventor's UCS, last in the panel as it is there
        btn = panel.add_big("ucs", "UCS",
                            "A coordinate system of its own: click its "
                            "origin, where X goes, then the side of Y. It "
                            "brings three planes, three axes and a point")
        btn.clicked.connect(lambda: self.work_pick.start("ucs", "points"))
        menu = QtWidgets.QMenu(self)
        for text, run in (
                ("Three Picks", lambda _=False: self.work_pick.start(
                    "ucs", "points")),
                ("By Numbers", lambda _=False: self._new_ucs())):
            menu.addAction(icons.icon("ucs", 32), i18n.tr(text)
                           ).triggered.connect(run)
        btn.setMenu(menu)
        btn.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)

        panel = tab.add_panel("Pattern")
        panel.add_small("pattern", "Rectangular Pattern").clicked.connect(
            lambda: self.new_feature(PatternFeature, mode="rectangular"))
        panel.add_small("pattern_circ", "Circular Pattern").clicked.connect(
            lambda: self.new_feature(PatternFeature, mode="circular"))
        panel.add_small("mirror", "Mirror").clicked.connect(
            lambda: self.new_feature(MirrorFeature))

    def _build_ribbon(self) -> None:
        r = self.ribbon
        self.actions_needing_body: List[QtWidgets.QToolButton] = []

        self._build_file_menu()

        # quick access toolbar, on its own row above the tabs
        # New asks what to make, as Inventor's does, rather than always
        # making a part
        r.add_quick_action("new", "New (Ctrl+N)").clicked.connect(
            self.new_any)
        r.add_quick_action("open", "Open (Ctrl+O)").clicked.connect(
            self.open_document)
        r.add_quick_action("save", "Save (Ctrl+S)").clicked.connect(
            lambda: self.save_document())
        r.add_quick_separator()
        # Inventor's lightning bolt: pull in the edits made to parts open in
        # other tabs.  Lit only when there is something to pull in.
        self.qat_update = r.add_quick_action("update", "Local Update (Ctrl+U)")
        self.qat_update.clicked.connect(self.local_update)
        self.qat_update.setEnabled(False)
        r.add_quick_separator()
        self.qat_undo = r.add_quick_action("undo", "Undo (Ctrl+Z)")
        self.qat_undo.clicked.connect(self.undo)
        self.qat_redo = r.add_quick_action("redo", "Redo (Ctrl+Y)")
        self.qat_redo.clicked.connect(self.redo)
        r.add_quick_separator()
        r.add_quick_action("iso", "Home view (F6)").clicked.connect(
            lambda: self.go_home())
        r.add_quick_action("fit", "Fit all (Home)").clicked.connect(
            lambda: self.viewport.fit_all(animate=True))
        r.add_quick_separator()
        r.add_quick_action("params", "Parameters (Ctrl+P)").clicked.connect(
            self.edit_parameters)
        r.add_quick_action("measure", "Measure").clicked.connect(
            self.open_measure)
        r.set_quick_off(prefs.prefs().quick_off)

        # -------------------------------------------------- 3D Model: features
        # ------------------------------------------------------- Sheet Metal
        # Inventor's tab for a sheet metal part, in its order, and
        # first, as Inventor shows it: hidden for any other part
        sheet = r.add_tab(TAB_SHEET)
        panel = sheet.add_panel("Sketch")
        self.sheet_sketch_button = panel.add_split(
            SKETCH_OPTIONS, "Create a sketch on a plane or a flat face (S)")
        self.sheet_sketch_button.setCheckable(False)
        self.sheet_sketch_button.chosen.connect(self._sketch_chosen)
        panel = sheet.add_panel("Create")
        panel.add_big("sm_face", "Face",
                      "A closed profile given the sheet's thickness"
                      ).clicked.connect(
            lambda: self.new_feature(SheetFaceFeature))
        panel.add_big("sm_flange", "Flange",
                      "Bend a wall up from edges of the sheet"
                      ).clicked.connect(lambda: self.new_feature(FlangeFeature))
        panel.add_big("sm_contour", "Contour\nFlange",
                      "An open path of lines, given the thickness and bent "
                      "at its corners").clicked.connect(
            lambda: self.new_feature(ContourFlangeFeature))
        panel.add_small("sm_hem", "Hem", "Fold the edge of the sheet back: "
                        "single, teardrop, rolled or double"
                        ).clicked.connect(lambda: self.new_feature(HemFeature))
        panel.add_small("sm_fold", "Fold", "Bend the sheet along a line "
                        "sketched on it").clicked.connect(
            lambda: self.new_feature(FoldFeature))
        panel = sheet.add_panel("Modify")
        panel.add_small("cut", "Cut", "Cut a profile through the sheet"
                        ).clicked.connect(
            lambda: self.new_feature(ExtrudeFeature, operation="cut"))
        panel.add_small("hole", "Hole").clicked.connect(
            lambda: self.new_feature(HoleFeature))
        panel.add_small("sm_corner_round", "Corner Round").clicked.connect(
            lambda: self.new_feature(FilletFeature))
        panel.add_small("sm_corner", "Corner Seam",
                        "Close the corner between two flanges made apart"
                        ).clicked.connect(
            lambda: self.new_feature(CornerSeamFeature))
        panel.add_small("punch", "Punch", "A punch from the tool library "
                        "at a sketch's points: round, square, obround, D, "
                        "double D, keyhole, or your own"
                        ).clicked.connect(self.new_punch)
        panel.add_small("tab_slot", "Tab and Slot", "Tabs on one part's "
                        "edge, slots with a fit in the other"
                        ).clicked.connect(
            lambda: self.new_print_feature(_printjoints().TabSlotFeature))
        panel = sheet.add_panel("Manufacture")
        panel.add_big("sheet_check", "Check\nSheet",
                      "The material's bend rules and the workshop's "
                      "machines against this part"
                      ).clicked.connect(lambda: _manufacture().sheet_check(
                          self))
        panel.add_small("bend_table", "Bend Table", "Every bend in the order "
                        "a brake does them").clicked.connect(
            lambda: _manufacture().bend_table(self))
        panel.add_small("shop", "Shop", "The plasma table, the torch "
                        "and the press brake, if there is one"
                        ).clicked.connect(lambda: _manufacture().shop(self))
        panel.add_small("punch_library", "Punch Library", "The punches, and your "
                        "own").clicked.connect(
            lambda: _manufacture().punch_library(self))
        panel = sheet.add_panel("Setup")
        panel.add_big("sm_defaults", "Sheet Metal\nDefaults",
                      "Thickness, bend radius and K-factor"
                      ).clicked.connect(self.edit_sheet_metal_defaults)
        panel = sheet.add_panel("Flat Pattern")
        panel.add_big("sm_flat", "Flat\nPattern",
                      "Lay the sheet flat and edit the flat pattern"
                      ).clicked.connect(self.enter_flat)

        # ------------------------------------------------------ Flat Pattern
        flat = r.add_tab(TAB_FLAT, contextual=True)
        panel = flat.add_panel("Create")
        panel.add_big("sm_perforation", "Bend\nPerforation",
                      "Slots down the bend lines with bridges between them, "
                      "for bending by hand").clicked.connect(
            lambda: self.edit_flat_feature(-1))
        panel = flat.add_panel("Manage")
        panel.add_big("sm_defaults", "Sheet Metal\nDefaults",
                      "Thickness, bend radius and K-factor"
                      ).clicked.connect(self.edit_sheet_metal_defaults)
        panel = flat.add_panel("Export")
        panel.add_big("export_dxf", "Save Copy\nAs DXF",
                      "The flat's size, and a DXF to cut from"
                      ).clicked.connect(self.show_flat_pattern)
        panel = flat.add_panel("Folded Part")
        panel.add_big("sm_folded", "Go to\nFolded Part",
                      "Back to the part as it is bent"
                      ).clicked.connect(self.exit_flat)
        panel = sheet.add_panel("Convert")
        panel.add_small("sm_to_standard", "Convert to Standard Part",
                        "Back to an ordinary part; the features stay"
                        ).clicked.connect(self.convert_to_standard)

        model = r.add_tab(TAB_MODEL)

        panel = model.add_panel("Sketch")
        self.sketch_button = panel.add_split(
            SKETCH_OPTIONS, "Create a sketch on a plane or a flat face (S)")
        self.sketch_button.setCheckable(False)
        self.sketch_button.chosen.connect(self._sketch_chosen)

        panel = model.add_panel("Create")
        panel.add_big("extrude", "Extrude", "Extrude a sketch profile (E)"
                      ).clicked.connect(lambda: self.new_feature(ExtrudeFeature))
        panel.add_big("revolve", "Revolve", "Revolve a profile about an axis (R)"
                      ).clicked.connect(lambda: self.new_feature(RevolveFeature))
        panel.add_small("sweep", "Sweep", "Sweep a profile along a path"
                        ).clicked.connect(lambda: self.new_feature(SweepFeature))
        panel.add_small("loft", "Loft", "Blend between sketch sections"
                        ).clicked.connect(lambda: self.new_feature(LoftFeature))
        panel.add_small("coil", "Coil",
                        "Wind a profile round an axis: a spring, a thread "
                        "or a flat spiral").clicked.connect(
            lambda: self.new_feature(CoilFeature))
        panel.add_small("emboss", "Emboss",
                        "Raise text or a profile out of a face, or engrave "
                        "it in, flat or curved").clicked.connect(
            lambda: self.new_feature(EmbossFeature))
        panel.add_small("rib", "Rib",
                        "A stiffening rib along sketch lines, down to the "
                        "next face").clicked.connect(
            lambda: self.new_print_feature(_printjoints().RibFeature))
        panel.add_small("decal", "Decal",
                        "A picture on a face, a label or a logo, flat or "
                        "round a cylinder; seen, the solid left as it is"
                        ).clicked.connect(
            lambda: self.new_print_feature(_printjoints().DecalFeature))
        panel.add_small("derive", "Derive",
                        "Another part's body brought in from its file and "
                        "held here by constraints, then joined, cut out or "
                        "kept as a solid; it follows its file"
                        ).clicked.connect(lambda: self.derive_part())
        panel.add_small("import", "Import", "Bring in a STEP / IGES body"
                        ).clicked.connect(self.import_geometry)
        panel.add_small("shaft", "Shaft",
                        "A turned shaft from its steps, sized from "
                        "bearings by name").clicked.connect(
            lambda: self.new_feature(ShaftFeature))

        panel = model.add_panel("Primitives")
        panel.add_small("box", "Box").clicked.connect(
            lambda: self.new_primitive("box"))
        panel.add_small("cylinder", "Cylinder").clicked.connect(
            lambda: self.new_primitive("cylinder"))
        panel.add_small("sphere", "Sphere").clicked.connect(
            lambda: self.new_primitive("sphere"))

        panel = model.add_panel("Modify")
        panel.add_big("hole", "Hole", "Place holes at sketch circle centres (H)"
                      ).clicked.connect(lambda: self.new_feature(HoleFeature))
        panel.add_big("fillet", "Fillet", "Round selected edges (F)"
                      ).clicked.connect(lambda: self.new_feature(FilletFeature))
        panel.add_small("chamfer", "Chamfer", "Chamfer selected edges"
                        ).clicked.connect(lambda: self.new_feature(ChamferFeature))
        panel.add_small("shell", "Shell", "Hollow the body out"
                        ).clicked.connect(lambda: self.new_feature(ShellFeature))
        panel.add_small("face_draft", "Draft",
                        "Lean faces so a moulded part comes out: from a "
                        "fixed plane, or about fixed edges"
                        ).clicked.connect(
            lambda: self.new_feature(FaceDraftFeature))
        panel.add_small("thread", "Thread",
                        "A cosmetic thread on a shaft or in a hole: the size "
                        "follows the face, pitch and hand are yours"
                        ).clicked.connect(lambda: self.new_feature(ThreadFeature))
        panel.add_small("combine", "Combine",
                        "Join, cut or intersect solids already made"
                        ).clicked.connect(
            lambda: self.new_feature(CombineFeature))
        panel.add_small("core_cavity", "Core/Cavity",
                        "The two halves of a mould about a part: its parting "
                        "line found, its holes closed, its shrinkage given"
                        ).clicked.connect(
            lambda: self.new_feature(CoreCavityFeature))
        panel.add_small("split", "Split",
                        "Split faces, or cut a solid in two, along a plane, "
                        "a surface or a flat face").clicked.connect(
            lambda: self.new_feature(SplitFeature))
        panel.add_small("direct_edit", "Direct",
                        "Move, rotate, size or delete faces of any solid, an "
                        "imported one included").clicked.connect(
            lambda: self.new_feature(DirectEditFeature))
        panel.add_small("press_pull", "Press Pull",
                        "Pull a face, and the feature that made it changes "
                        "with it: a distance, a diameter, a dimension. Pull "
                        "an edge for a fillet  (Q)").clicked.connect(
            self.press_pull)
        panel.add_small("move", "Move Body").clicked.connect(
            lambda: self.new_feature(MoveFeature))
        from ..core.bendpart import BendPartFeature, TwistFeature
        panel.add_small("bend_part", "Bend Part",
                        "Bend a solid round a line sketched across it"
                        ).clicked.connect(
            lambda: self.new_feature(BendPartFeature))
        panel.add_small("twist", "Twist",
                        "Turn a solid about an axis, more and more along it"
                        ).clicked.connect(
            lambda: self.new_feature(TwistFeature))
        panel.add_small("delete", "Delete Body",
                        "Take solids out of a multibody part, as a step in "
                        "the tree").clicked.connect(
            lambda: self.new_feature(DeleteBodyFeature))

        from .surface_ui import add_panel
        add_panel(self, model)

        self._work_and_pattern(model)
        # on Sheet Metal as well, where Inventor has them
        self._work_and_pattern(sheet)
        sheet.arrange("Sketch", "Create", "Modify", "Work Features",
                      "Pattern", "Setup", "Convert", "Manufacture",
                      "Flat Pattern")

        panel = model.add_panel("Convert")
        panel.add_small("sm_convert", "Convert to Sheet Metal",
                        "Make this part sheet metal: it keeps its file and "
                        "its features, and gains the Sheet Metal tab"
                        ).clicked.connect(self.convert_to_sheet_metal)
        panel.add_small("convert_mesh", "Convert Mesh",
                        "Make the round holes and posts of an imported mesh "
                        "truly round"
                        ).clicked.connect(
            lambda: self.new_feature(ConvertMeshFeature))

        # its panels are filled with Manage's, further down
        print_tab = r.add_tab(TAB_PRINT)

        from .sketch3d_ui import fill_tab
        fill_tab(self, r.add_tab(TAB_SKETCH3D, contextual=True))

        # ------------------------------------------------------------ Sketch
        sketch = r.add_tab(TAB_SKETCH, contextual=True)

        panel = sketch.add_panel("Create")
        self.tool_buttons: Dict[str, QtWidgets.QToolButton] = {}
        self.line_button = panel.add_split(LINE_OPTIONS, "Chained lines (L)",
                                          brief=True)

        # circle and arc each one button with their variants behind it, as
        # Inventor has them; the button keeps the one last used
        self.circle_button = panel.add_split(CIRCLE_OPTIONS, "Circles (C)",
                                             brief=True)
        self.arc_button = panel.add_split(ARC_OPTIONS, "Arcs (A)", brief=True)
        for split in (self.line_button, self.circle_button, self.arc_button):
            split.chosen.connect(self._tool_button)
            for key in split.keys:
                self.tool_buttons[key] = split
            split.remember_as("sketch/last_%s" % split.keys[0])

        # Rectangle, slot and polygon share one button with a drop-down, the
        # way Inventor groups them.  The button remembers the variant last
        # used, so the common two-point rectangle stays a single click.
        self.rect_button = panel.add_split(RECT_OPTIONS,
                                           "Rectangles, slots and polygons",
                                           brief=True)
        self.rect_button.chosen.connect(self.set_sketch_tool)
        self.rect_button.remember_as("sketch/last_rect")
        for key in self.rect_button.keys:
            self.tool_buttons[key] = self.rect_button

        for key, icon_name, label in (("fillet2d", "fillet2d", "Fillet"),
                                      ("chamfer2d", "chamfer2d", "Chamfer"),
                                      ("text", "text", "Text"),
                                      ("point", "point", "Point")):
            btn = panel.add_small(icon_name, label, checkable=True)
            btn.clicked.connect(lambda _=False, k=key: self._tool_button(k))
            self.tool_buttons[key] = btn

        panel.add_big("project_geometry", "Project\nGeometry",
                      "Bring model edges onto this sketch plane"
                      ).clicked.connect(self.project_geometry)

        panel = sketch.add_panel("Modify")
        # Inventor's nine, read down its columns
        for key, icon_name, label, tip in (
                ("move", "sk_move", "Move", "Move what is picked"),
                ("copy", "sk_copy", "Copy", "Copy what is picked"),
                ("rotate", "sk_rotate", "Rotate", "Turn what is picked"),
                ("trim", "trim", "Trim", "Take a piece off a curve"),
                ("extend", "sk_extend", "Extend",
                 "Run a curve on to the next one in its way"),
                ("split", "sk_split", "Split",
                 "Make a curve two where another crosses it"),
                ("scale", "sk_scale", "Scale",
                 "Make what is picked bigger or smaller"),
                ("stretch", "sk_stretch", "Stretch",
                 "Move the ends in a box, and stretch what they are on"),
                ("offset", "offset", "Offset", "A copy at a distance (O)")):
            btn = panel.add_small(icon_name, label, tip, checkable=True)
            btn.clicked.connect(lambda _=False, k=key: self._tool_button(k))
            self.tool_buttons[key] = btn

        # copies of what is picked, as Inventor's sketch has (GitHub #63)
        panel = sketch.add_panel("Pattern")
        from .sketch_pattern import open_pattern
        panel.add_small("pattern", "Rectangular",
                        "Rows and columns of the picked sketch geometry"
                        ).clicked.connect(
            lambda: open_pattern(self, "rect"))
        panel.add_small("pattern_circ", "Circular",
                        "Copies of the picked sketch geometry round a centre"
                        ).clicked.connect(
            lambda: open_pattern(self, "circ"))
        panel.add_small("mirror", "Mirror",
                        "The picked sketch geometry reflected in a line, "
                        "held symmetric to it").clicked.connect(
            lambda: open_pattern(self, "mirror"))

        # a grid of icons, as Inventor's: the signs are the ones drawn on the
        # sketch, and in words it was the widest group of all.  With only
        # the few of the Simple level there is room for the words
        panel = sketch.add_panel("Constrain")
        panel.icons_past = 6
        btn = panel.add_big("dimension", "Dimension",
                            "Add a driving dimension (D)", checkable=True)
        btn.clicked.connect(lambda _=False: self._tool_button("dimension"))
        self.tool_buttons["dimension"] = btn

        self.constraint_buttons: Dict[str, QtWidgets.QToolButton] = {}
        for key, icon_name, label, tip in (
                # Inventor's grid, read down its columns, Midpoint where
                # it has Smooth
                ("coincident", "c_coincident", "Coincident",
                 "Coincident: joins two points, or puts a point on a line or a curve"),
                ("parallel", "c_parallel", "Parallel",
                 "Parallel: makes lines run the same way"),
                ("tangent", "c_tangent", "Tangent",
                 "Tangent: makes a curve touch a line or another curve smoothly"),
                ("collinear", "c_collinear", "Collinear",
                 "Collinear: puts lines on one straight line"),
                ("perpendicular", "c_perpendicular", "Perpendicular",
                 "Perpendicular: sets two lines at right angles"),
                ("midpoint", "c_midpoint", "Midpoint",
                 "Midpoint: holds a point at the middle of a line"),
                ("concentric", "c_concentric", "Concentric",
                 "Concentric: gives circles and arcs one centre"),
                ("horizontal", "c_horizontal", "Horizontal",
                 "Horizontal (-): levels lines, or two points with each other"),
                ("symmetric", "c_symmetric", "Symmetric",
                 "Symmetric: mirrors two points, lines or circles about a line"),
                ("ground", "c_fix", "Fix",
                 "Fix: holds geometry where it stands in the sketch"),
                ("vertical", "c_vertical", "Vertical",
                 "Vertical (I): makes lines upright, or sets two points one above the other"),
                ("equal", "c_equal", "Equal",
                 "Equal (=): gives lines the same length, and circles and arcs the same radius"),
                ("point_on", "c_pointon", "Point On",
                 "Point On: holds a point on a line or a curve")):
            b = panel.add_small(icon_name, label, tip)
            # works either way round: pick geometry first, or the constraint
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self._constraint_button(k))
            self.constraint_buttons[key] = b

        panel.add_small("sk_check", "Check Profile",
                        "Find open ends and preview joins before adding constraints"
                        ).clicked.connect(self.check_sketch_profile)
        panel = sketch.add_panel("Insert")
        panel.add_small("insert_image", "Insert Image",
                        "Put a picture on the sketch to trace over: a photo, "
                        "a scan or a drawing. Drag it to move, its corners to "
                        "scale, its round grip to turn it"
                        ).clicked.connect(self.insert_sketch_image)
        panel.add_small("import_dxf", "Import DXF",
                        "Bring the lines, arcs, circles and text of a DXF "
                        "into this sketch, as Inventor's Insert ACAD: a "
                        "title block drawn in AutoCAD, say; or the outlines "
                        "of an SVG drawn in Inkscape"
                        ).clicked.connect(self.import_sketch_dxf)
        panel.add_small("export_dxf", "Export DXF").clicked.connect(
            self.export_sketch_dxf)

        panel = sketch.add_panel("Format")
        self.construction_btn = panel.add_small(
            "construction", "Construction",
            "Turn what is picked into construction and back; with nothing "
            "picked, draw construction until it is clicked again",
            checkable=True)
        self.construction_btn.clicked.connect(
            lambda *_a: (self.editor.toggle_construction(),
                            self._sync_construction_btn()))
        self.editor.construction_mode_changed.connect(
            self._sync_construction_btn)
        panel.add_small(
            "driven_dimension", "Driven Dimension",
            "Turn picked dimensions into ones that read the sketch, shown "
            "in brackets, and back").clicked.connect(self._swap_driven)
        # Show Grid and Snap to Grid live on the status bar while sketching,
        # with the rest of Inventor's sketch toggles
        panel.add_small("delete", "Delete").clicked.connect(
            self.editor.delete_selected)

        panel = sketch.add_panel("Exit")
        panel.add_big("finish", "Finish\nSketch", "Leave sketch mode (Esc Esc)"
                      ).clicked.connect(self.finish_sketch)

        # ---------------------------------------------------------- Assemble
        assemble = r.add_tab(TAB_ASSEMBLE)

        panel = assemble.add_panel("Component")
        # Place and Place from Library share a button, as Inventor's Place
        # and Place from Content Center do
        self.place_button = panel.add_split(PLACE_OPTIONS,
                                            "Bring a part or sub-assembly in")
        self.place_button.setCheckable(False)
        self.place_button.chosen.connect(self._place_chosen)
        panel.add_small("create_part", "Create",
                        "Create Component: a new part made in place. Name "
                        "it, then click a flat face or an origin plane for "
                        "its first sketch; it stays flush to it"
                        ).clicked.connect(self.assembly_ui.create_component)
        panel.add_small("delete", "Delete").clicked.connect(
            self.delete_selected_component)
        panel.add_small("open", "Open Part").clicked.connect(
            self.open_selected_component)

        panel = assemble.add_panel("Position")
        self.move_button = panel.add_big(
            "free_move", "Free\nMove", "Drag a component in the view (M)",
            checkable=True)
        self.move_button.clicked.connect(
            lambda: self.toggle_component_tool("move"))
        self.rotate_button = panel.add_big(
            "free_rotate", "Free\nRotate", "Spin a component in the view",
            checkable=True)
        self.rotate_button.clicked.connect(
            lambda: self.toggle_component_tool("rotate"))
        panel.add_small("move_to", "Move To...", "Type an exact placement"
                        ).clicked.connect(self.assembly_ui.move_selected)
        panel.add_small("c_fix", "Ground",
                        "Pin the selected component so the solver leaves it"
                        ).clicked.connect(self.ground_selected_component)
        self.free_button = panel.add_big(
            "free_mode", "Free\nMode", "Let everything go: parts fall and "
            "swing on their constraints, and you can grab and pull them. "
            "Stop puts them all back", checkable=True)
        self.free_button.clicked.connect(lambda: self.free.toggle())

        # ------------------------------------------- the assembly's 3D Model
        # sketches of the assembly itself and features made from them,
        # cutting the parts where they sit (GitHub #56)
        asm_model = r.add_tab(TAB_ASM_MODEL, label="3D Model")
        panel = asm_model.add_panel("Sketch")
        panel.add_big("sketch", "Start\n2D Sketch",
                      "A sketch kept in the assembly, not in any part: on an "
                      "origin or work plane, or a flat face of a component. "
                      "For laying things out and for hole centres"
                      ).clicked.connect(lambda: self.asm_sketch.start())
        panel = asm_model.add_panel("Modify")
        panel.add_big("extrude", "Extrude",
                      "Cut an assembly sketch's regions through the parts "
                      "where they sit; their own files are not changed"
                      ).clicked.connect(lambda: self.asm_sketch.extrude())
        panel.add_big("hole", "Hole",
                      "A hole at each point and circle centre of an assembly "
                      "sketch, through the parts where they sit"
                      ).clicked.connect(lambda: self.asm_sketch.hole())
        panel.add_small("cutout_for", "Cutout For",
                        "A component's shape, and a clearance, cut out of "
                        "others").clicked.connect(
            lambda: self.assembly_ui.tools.cutout())
        panel.add_small("holes_from", "Holes From",
                        "Holes where another part's holes are"
                        ).clicked.connect(
            lambda: self.assembly_ui.tools.holes_from())
        panel = asm_model.add_panel("Work Features")
        btn = panel.add_big("plane", "Plane",
                      "A work plane of the assembly, to sketch on"
                      )
        btn.clicked.connect(
            lambda: self.assembly_ui.start_work_tool("plane"))
        self._work_menu(btn, "plane", self._asm_work_option)
        btn = panel.add_small("axis", "Axis", "A work axis of the assembly"
                        )
        btn.clicked.connect(
            lambda: self.assembly_ui.start_work_tool("axis"))
        self._work_menu(btn, "axis", self._asm_work_option)
        btn = panel.add_small("point", "Point", "A work point of the assembly"
                        )
        btn.clicked.connect(
            lambda: self.assembly_ui.start_work_tool("point"))
        self._work_menu(btn, "point", self._asm_work_option)

        # exploded views, for drawings and instructions
        from .explode_ui import ExplodePanel
        self.explode_panel = ExplodePanel(self)
        explode = r.add_tab(TAB_EXPLODE)
        panel = explode.add_panel("Exploded View")
        bar = QtWidgets.QWidget()
        bar.setFixedHeight(68)
        rows = QtWidgets.QVBoxLayout(bar)
        rows.setContentsMargins(2, 2, 2, 2)
        rows.setSpacing(3)
        self.explode_combo = QtWidgets.QComboBox()
        self.explode_combo.setMinimumWidth(130)
        self.explode_combo.setToolTip(
            "Show the assembly as it is, or one of its exploded views")
        self.explode_step = QtWidgets.QComboBox()
        self.explode_step.setToolTip(
            "All of it pulled apart, or one step as an instruction page "
            "shows it")
        rows.addWidget(self.explode_combo)
        rows.addWidget(self.explode_step)
        panel.add_widget(bar)
        self.explode_combo.activated.connect(
            lambda _i: self.explode_panel.show(
                self.explode_combo.currentData() or "", 0))
        self.explode_step.activated.connect(
            lambda _i: self.explode_panel.show(
                self.explode_combo.currentData() or "",
                self.explode_step.currentData() or 0))
        panel = explode.add_panel("Move Parts")
        self.tweak_button = panel.add_big(
            "explode", "Tweak", "Drag parts out of the assembly into the "
            "exploded view shown; picked parts go together", checkable=True)
        self.tweak_button.clicked.connect(
            lambda: self.explode_panel.toggle_tweak())
        panel.add_small("auto_explode", "Auto Explode",
                        "A new exploded view, worked out from how the "
                        "assembly is constrained, in steps"
                        ).clicked.connect(
            lambda: self.explode_panel.new_view())
        panel.add_small("assembly_order", "Suggest Steps",
                        "The steps put in an order the parts can really go "
                        "in: what is in the way of a later part goes on "
                        "after it").clicked.connect(
            lambda: self.explode_panel.suggest_steps())
        panel.add_small("add_move", "Add Move...",
                        "Slide or turn the picked parts an exact amount, in "
                        "a step").clicked.connect(
            lambda: self.explode_panel.add_move())
        panel.add_small("edit", "Moves...",
                        "Every move of the exploded view shown: steps, "
                        "distances, trails").clicked.connect(
            lambda: self.explode_panel.edit_moves())
        panel = explode.add_panel("Views")
        panel.add_small("new", "Empty View", "A new exploded view with no "
                        "moves yet").clicked.connect(
            lambda: self.explode_panel.empty_view())
        panel.add_small("rename", "Rename", "Rename the exploded view "
                        "shown").clicked.connect(
            lambda: self.explode_panel.rename_view())
        panel.add_small("delete", "Delete View", "Delete the exploded view "
                        "shown").clicked.connect(
            lambda: self.explode_panel.delete_view())
        panel = explode.add_panel("Output")
        panel.add_big("make_manual", "Make\nManual",
                      "Assembly instructions from the exploded view: a "
                      "parts page with counts, then a page per step with "
                      "what goes on and arrows, as a drawing"
                      ).clicked.connect(
            lambda: self.explode_panel.make_manual())

        # the assembly's own work features (GitHub #46)
        panel = assemble.add_panel("Work Features")
        btn = panel.add_big("plane", "Plane",
                      "A work plane of the assembly, made as a part's is: "
                      "drag off a face or plane, or click edges and corners "
                      "of components. It follows them. Constraints can use "
                      "it."
                      )
        btn.clicked.connect(
            lambda: self.assembly_ui.start_work_tool("plane"))
        self._work_menu(btn, "plane", self._asm_work_option)
        btn = panel.add_small("axis", "Axis",
                        "A work axis: a straight edge or round face, where "
                        "two planes meet, or through two corners"
                        )
        btn.clicked.connect(
            lambda: self.assembly_ui.start_work_tool("axis"))
        self._work_menu(btn, "axis", self._asm_work_option)
        btn = panel.add_small("point", "Point",
                        "A work point on a corner, or at the centre of a "
                        "round edge"
                        )
        btn.clicked.connect(
            lambda: self.assembly_ui.start_work_tool("point"))
        self._work_menu(btn, "point", self._asm_work_option)

        panel = assemble.add_panel("Relationships")
        panel.add_big("joint", "Joint",
                      "How two components move against each other, in one go: "
                      "a hinge, a slider, a ball in its socket (J)"
                      ).clicked.connect(lambda: self.assembly_ui.joint())
        panel.add_big("c3d_constrain", "Constrain",
                      "Place a constraint between two components (C)"
                      ).clicked.connect(lambda: self.assembly_ui.constrain(MATE))
        panel.add_more("c3d_insert", "Assemble",
                       "Pick a face on the part to move, then where it goes: "
                       "the constraint is worked out and placed, pair after "
                       "pair"
                       ).clicked.connect(lambda: self.assembly_ui.assemble())
        # their signs in the view, as Inventor has them in this panel
        relations = self.assembly_ui.relations
        self.show_relations_button = panel.add_small(
            "rel_show", "Show",
            "The signs of a component's constraints and joints, in the view: "
            "of those picked, or of each one clicked next", checkable=True)
        self.show_relations_button.clicked.connect(
            lambda: relations.ask())
        self.show_sick_button = panel.add_small(
            "rel_sick", "Show Sick",
            "The signs of the constraints and joints that cannot be held")
        self.show_sick_button.clicked.connect(lambda: relations.show_sick())
        self.show_sick_button.setEnabled(False)
        panel.add_small("rel_hide", "Hide All",
                        "Take the signs of constraints and joints out of the "
                        "view").clicked.connect(lambda: relations.hide())

        tools = lambda name: (lambda _c=False: getattr(  # noqa: E731
            self.assembly_ui.tools, name)())
        panel.add_more("c3d_motion", "Motion",
                        "Gear, belt, screw, rack or cam: one constraint's "
                        "value driven by another's").clicked.connect(
            tools("motion"))

        # where Inventor has them; they stand on Manage as well
        panel = assemble.add_panel("Manage")
        panel.add_big("bom", "Bill of\nMaterials",
                      "What the assembly is made of, counted"
                      ).clicked.connect(self.show_bom)
        panel.add_big("params", "Parameters", "Named parameters (Ctrl+P)"
                      ).clicked.connect(self.edit_parameters)

        panel = assemble.add_panel("Ports")
        panel.add_big("by_port", "By Port",
                      "Assemble by Port: a shaft's end into a hole's mouth, "
                      "a library part's named face onto another"
                      ).clicked.connect(tools("by_port"))
        panel.add_small("fit_auto", "Fit",
                        "Fit Automatically: the picked component into the "
                        "closest free hole or onto the shaft its size"
                        ).clicked.connect(tools("fit"))
        panel.add_small("place_patterned", "Place Patterned",
                        "A component put in one hole by its port, put in "
                        "every other hole like it").clicked.connect(
            tools("place_patterned"))

        panel = assemble.add_panel("Pattern")
        panel.add_small("pattern_component", "Pattern",
                        "Pattern Component: copies of the picked components "
                        "in rows or round an axis, that follow them"
                        ).clicked.connect(tools("pattern"))
        panel.add_small("copy_components", "Copy",
                        "Copy Components: the picked ones again, with the "
                        "constraints between them").clicked.connect(
            tools("copies"))
        panel.add_small("mirror", "Mirror",
                        "Mirror Components about a plane, with right-hand "
                        "versions of parts that need one").clicked.connect(
            tools("mirror"))
        panel.add_small("stack", "Stack",
                        "Copies of the picked part back to back"
                        ).clicked.connect(tools("stack"))

        panel = assemble.add_panel("Motion")
        panel.add_big("drive", "Drive",
                      "Drive a constraint: step its value, watch, and stop "
                      "at a collision").clicked.connect(tools("drive"))

        assemble.arrange("Component", "Position", "Relationships", "Pattern",
                         "Manage", "Work Features", "Ports", "Motion")
        panel = assemble.add_panel("Assembly Features")
        panel.add_small("hole", "Hole",
                        "A hole through several parts at once, where they "
                        "sit").clicked.connect(tools("hole"))
        panel.add_small("combine", "Combine",
                        "Cut a part out of another, join them, or keep where "
                        "they meet, without opening either: a mould's cavity "
                        "in its block").clicked.connect(tools("combine"))
        panel.add_small("cutout_for", "Cutout For",
                        "A component's shape, and a clearance, cut out of "
                        "others").clicked.connect(tools("cutout"))
        panel.add_small("holes_from", "Holes From",
                        "Holes where another part's holes are").clicked.connect(
            tools("holes_from"))
        panel.add_small("finger_joint", "Joint Between Parts",
                        "Fingers, tabs, dovetails or a twist lock where two "
                        "parts meet, cut where they sit").clicked.connect(
            tools("joint"))
        panel.add_small("keepout", "Keep-outs",
                        "Room cables and connectors need, and what is in "
                        "it").clicked.connect(tools("keepouts"))
        panel.add_small("asm_features", "Features",
                        "Every pattern, joint and assembly cut").clicked.connect(
            tools("items"))

        # --------------------------------------------------------------- CAM

        # ------------------------------------------------------------ Design
        # Inventor's Design tab in an assembly: the Frame Generator
        frame = r.add_tab(TAB_FRAME)
        design = r.add_tab(TAB_DESIGN)
        panel = frame.add_panel("Frame")
        panel.add_big("frame_insert", "Insert\nFrame",
                      "Frame members on the lines of a skeleton's sketch"
                      ).clicked.connect(self.insert_frame)
        panel.add_big("frame_change", "Change",
                      "Change Frame: new sizes, placement or material for "
                      "members already made").clicked.connect(
            lambda: self.change_frame())
        panel.add_small("frame_refresh", "Refresh",
                        "Bring every frame up to its skeleton").clicked.connect(
            lambda: self.assembly_ui.rebuild())
        panel = frame.add_panel("Pipe")
        panel.add_big("pipe_insert", "Insert\nPipe",
                      "Copper tube along a skeleton's lines, bent at the "
                      "corners, with insulation if it has any"
                      ).clicked.connect(self.insert_pipe)
        panel.add_big("pipe_corners", "Pipe\nCorners",
                      "Piping mode: a small button on every pipe corner in "
                      "the view, to make it a bend or an elbow fitting. "
                      "Esc or click again to finish"
                      ).clicked.connect(self.pipe_corners)
        panel.add_big("pipe_cutlist", "Cut\nList",
                      "Every pipe's cut length, bends and insulation, and "
                      "the total tube per size").clicked.connect(
            self.pipe_cut_list)
        panel = frame.add_panel("End Treatments")
        for kind, icon, label, tip in (
                ("miter", "frame_miter", "Miter",
                 "Miter Corners: two members cut to meet on the half angle"),
                ("corner", "frame_corner", "Corner\nJoint",
                 "One member stopped at the other's side, the other run on "
                 "to its outside"),
                ("trim_face", "frame_trim", "Trim - Extend",
                 "Trim and Extend to a Face"),
                ("notch", "frame_notch", "Notch",
                 "Notch Frame Members: the other's outline cut out"),
                ("lengthen", "frame_lengthen", "Lengthen - Shorten",
                 "Lengthen - Shorten Frame Members")):
            add = panel.add_big if kind in ("miter", "corner") \
                else panel.add_small
            add(icon, label, tip).clicked.connect(
                lambda _c=False, k=kind: self.end_treatment(k))
        panel.add_big("corners_intent", "Corners by\nIntent",
                      "The joint each corner wants, from how the members "
                      "meet: miters, a leg cut to two rails, ends on a side"
                      ).clicked.connect(
            lambda: _manufacture().corners_by_intent(self))
        panel.add_small("sm_face", "End Plate",
                        "Close member ends with sheet metal and optional galvanizing holes"
                        ).clicked.connect(lambda: self.frame_end_plate())
        panel.add_small("frame_untreat", "Remove End Treatments",
                        "The picked members back as Insert Frame made them"
                        ).clicked.connect(lambda: self.frame_action("remove"))
        panel = frame.add_panel("Fabrication")
        panel.add_big("saw_cutlist", "Saw Cut\nList",
                      "Every straight member's cut length and end angles, "
                      "nested into stock bars").clicked.connect(
            lambda: _manufacture().saw_cut_list(self))
        panel.add_small("base_plate", "Base Plate", "A plate across a picked "
                        "member's end, bolt holes in its corners"
                        ).clicked.connect(
            lambda: _manufacture().base_plate(self))
        panel.add_small("gusset", "Gusset", "A gusset in the corner "
                        "two picked members make").clicked.connect(
            lambda: _manufacture().gusset(self))
        panel = frame.add_panel("Weld")
        panel.add_big("welds", "Fillet\nWeld",
                      "A weld bead where two parts meet: a face on each, and "
                      "the throat. A real body, that follows the joint and "
                      "counts in the weight").clicked.connect(
            lambda: _weld().fillet_weld(self))
        panel.add_small("weld_joints", "Weld All Joints",
                        "A bead at every joint of the frame, sized from the "
                        "thinner wall").clicked.connect(
            lambda: _weld().weld_joints(self))
        panel.add_small("weld_report", "Weld Bead Report",
                        "Every bead's size, length and weight; in a frame "
                        "not welded yet, the welds its joints call for"
                        ).clicked.connect(lambda: _weld().bead_report(self))
        panel = frame.add_panel("Piping and Cables")
        panel.add_small("pipe_bends", "Pipe Bends", "Each pipe against "
                        "the bender, with its XYZ and YBC bend tables"
                        ).clicked.connect(
            lambda: _manufacture().pipe_bends(self))
        panel.add_small("line_number", "Line Number", "The picked pipes' "
                        "line number and flow").clicked.connect(
            lambda: _manufacture().line_number(self))
        panel.add_small("spool_drawing", "Spool Drawing", "A drawing of one line: "
                        "its pipes, cut lengths and bend tables"
                        ).clicked.connect(
            lambda: _manufacture().spool_drawing(self))
        panel.add_small("wire_lengths", "Wire Lengths", "Each cable's routed "
                        "length and the length to cut").clicked.connect(
            lambda: _manufacture().wire_lengths(self))
        panel = design.add_panel("Fasten")
        panel.add_big("bolted", "Bolted\nConnection",
                      "A screw sized from the hole, long enough for what "
                      "it clamps, with washers and a nut"
                      ).clicked.connect(lambda: self.inspect6.bolted())
        panel.add_big("insert_fasteners", "Insert\nFasteners",
                      "Bolted connections in a hole and every hole like it"
                      ).clicked.connect(lambda: self.inspect6.bolted(True))
        panel.add_small("bolt_to_slot", "Bolt to Slot", "A plate on a slotted "
                        "extrusion held to it: slot nuts, and screws as "
                        "long as the slot allows").clicked.connect(
            lambda: self.inspect6.bolt_to_slot())
        panel.add_small("heat_set_insert", "Heat-Set Insert", "Brass "
                        "inserts in a printed part, their holes cut to size"
                        ).clicked.connect(
            lambda: self.inspect6.heat_insert())
        # the Frame Generator's first few, where Inventor has them; the
        # Frame tab has them all
        panel = design.add_panel("Frame")
        panel.add_big("frame_insert", "Insert\nFrame",
                      "Frame members on the lines of a skeleton's sketch"
                      ).clicked.connect(self.insert_frame)
        panel.add_small("frame_change", "Change",
                        "Change Frame: new sizes, placement or material for "
                        "members already made").clicked.connect(
            lambda: self.change_frame())
        for kind, icon, label, tip in (
                ("miter", "frame_miter", "Miter",
                 "Miter Corners: two members cut to meet on the half angle"),
                ("notch", "frame_notch", "Notch",
                 "Notch Frame Members: the other's outline cut out"),
                ("corner", "frame_corner", "Corner Joint",
                 "One member stopped at the other's side, the other run on "
                 "to its outside"),
                ("trim_face", "frame_trim", "Trim - Extend",
                 "Trim and Extend to a Face"),
                ("lengthen", "frame_lengthen", "Lengthen - Shorten",
                 "Lengthen - Shorten Frame Members")):
            panel.add_small(icon, label, tip).clicked.connect(
                lambda _c=False, k=kind: self.end_treatment(k))
        for icon_name, label, kind, tip in (
                ("shaft_gen", "Shaft", "shaft", "A stepped shaft, and its "
                 "stress and deflection on two bearings"),
                ("spur_gears", "Spur\nGears", "gear", "A gear or a "
                 "meshing pair"),
                ("bearing", "Bearing", "bearing", "The smallest bearing "
                 "on a shaft that lasts, with its life"),
                ("pulley", "Pulley", "pulley", "A GT2 pulley, and its belt"),
                ("spring_gen", "Compression", "spring", "A compression "
                 "spring: rate, solid length, stress")):
            if kind == "shaft":
                panel = design.add_panel("Power Transmission")
            elif kind == "spring":
                panel = design.add_panel("Spring")
            add = panel.add_small if kind in ("bearing", "pulley") \
                else panel.add_big
            add(icon_name, label, tip).clicked.connect(
                lambda _=False, k=kind: self.inspect6.generator(k))
        panel = frame.add_panel("Analysis")
        panel.add_big("frame_analysis", "Frame\nAnalysis",
                      "Experimental. How a frame copes: stood on its feet, "
                      "loaded on top "
                      "and in the wind, its sag, stresses and frequencies"
                      ).clicked.connect(self.frame_analysis)
        panel = frame.add_panel("Profiles")
        panel.add_big("frame_library", "Profile\nLibrary",
                      "The profile families and their sizes; your own too"
                      ).clicked.connect(self.profile_library)
        cam = r.add_tab(TAB_CAM)

        panel = cam.add_panel("Sheet")
        panel.add_big("cam_sheet", "Sheet\nand Tool",
                      "Stock size, thickness and the cutter (Ctrl+E)"
                      ).clicked.connect(self.cam_ui.sheet_dialog)
        panel.add_small("regenerate", "Regenerate",
                        "Re-read every part from disk, keeping the layout"
                        ).clicked.connect(self.cam_ui.regenerate)
        panel.add_small("params", "Parameters", "Named parameters (Ctrl+P)"
                        ).clicked.connect(self.edit_parameters)
        panel.add_small("iclogic", "icLogic", "Rules that drive this sheet"
                        ).clicked.connect(self.show_rules)

        panel = cam.add_panel("Parts")
        panel.add_big("cam_add_part", "Add\nPart", "Put a part on the sheet (P)"
                      ).clicked.connect(self.cam_ui.add_part)
        panel.add_small("cut_face", "Cut Face...",
                        "Which face of the part lies on the sheet"
                        ).clicked.connect(self.cut_face_of_selected)
        panel.add_small("open", "Open Part").clicked.connect(
            self.open_selected_cam_part)
        panel.add_small("delete", "Delete").clicked.connect(
            self.delete_selected_cam_part)

        panel = cam.add_panel("Layout")
        panel.add_big("nest", "Nest\nParts",
                      "Lay the parts out close together, by their outline or "
                      "for straight cuts, on as few sheets as will do"
                      ).clicked.connect(self.cam_ui.nest_dialog)
        panel.add_big("auto_arrange", "Auto\nArrange",
                      "Lay every part out on a grid with a tool-sized gap"
                      ).clicked.connect(self.cam_ui.auto_arrange)
        self.cam_move_button = panel.add_big(
            "move_parts", "Move\nParts", "Drag parts around the sheet (M)",
            checkable=True)
        self.cam_move_button.clicked.connect(
            lambda: self.toggle_cam_tool("move"))
        panel.add_small("rotate_90", "Rotate 90").clicked.connect(
            lambda: self.rotate_selected_cam_part(90.0))
        panel.add_small("mirror", "Mirror").clicked.connect(
            self.mirror_selected_cam_part)
        panel.add_small("cam_move_to", "Move To...").clicked.connect(
            self.move_selected_cam_part)

        panel.add_small("sheet_prev", "Previous Sheet",
                        "Look at the sheet before this one"
                        ).clicked.connect(lambda: self.cam_ui.step_sheet(-1))
        panel.add_small("sheet_next", "Next Sheet",
                        "Look at the next sheet of the nest"
                        ).clicked.connect(lambda: self.cam_ui.step_sheet(1))

        panel = cam.add_panel("Toolpath")
        panel.add_big("export_dxf", "Export\nDXF",
                      "Write the compensated toolpath for MyPlasm"
                      ).clicked.connect(self.cam_ui.export_dxf)
        panel.add_big("write_gcode", "Write\nG-code",
                      "Write the toolpath as G-code for the sheet's process: "
                      "plasma for MyPlasm, or the spindle in light passes"
                      ).clicked.connect(self.cam_ui.write_gcode)
        panel.add_small("gcode_simulate", "Simulate",
                        "Play the G-code back before it runs"
                        ).clicked.connect(self.cam_ui.simulate_gcode)
        self.cam_paths_button = panel.add_small(
            "toolpath", "Show Toolpath",
            "Draw the offset paths over the parts", checkable=True)
        self.cam_paths_button.setChecked(True)
        self.cam_paths_button.toggled.connect(self.cam_ui.toggle_paths)
        panel.add_small("top", "Look Down").clicked.connect(
            lambda: self.viewport.set_view("top"))

        # ----------------------------------------------------------- Drawing
        # Inventor's two drawing tabs: Place Views, then Annotate, laid out
        # panel for panel as Inventor's are, with Tools after them
        ui = self.drawing_ui
        place = r.add_tab(TAB_DRAWING)
        panel = place.add_panel("Create")
        panel.add_big("dv_base", "Base",
                      "Put a part or assembly on the sheet"
                      ).clicked.connect(ui.place_base_view)
        panel.add_big("dv_projected", "Projected",
                      "A view turned from the selected one"
                      ).clicked.connect(ui.add_projected)
        panel.add_big("dv_auxiliary", "Auxiliary",
                      "Click a view, then drag out from it in the direction "
                      "to look from, and click"
                      ).clicked.connect(ui.add_auxiliary)
        panel.add_big("dv_section", "Section",
                      "Click a view, draw the cut line across it, then "
                      "drag the section out to one side"
                      ).clicked.connect(ui.add_section)
        panel.add_big("dv_detail", "Detail",
                      "Enlarge part of the selected view"
                      ).clicked.connect(ui.add_detail)
        panel.add_big("dv_overlay", "Overlay",
                      "Draw a view of an assembly in its other positions "
                      "as well, in thin chain lines: a lid open over the "
                      "lid shut").clicked.connect(ui.add_overlay)

        panel = place.add_panel("Modify")
        panel.add_big("dv_break", "Break",
                      "Leave out the middle of a long view: click where the "
                      "part to leave out starts, then where it ends"
                      ).clicked.connect(ui.add_break)
        panel.add_big("dv_breakout", "Break\nOut",
                      "Open a view to show inside: click round the area, "
                      "right-click, then how deep").clicked.connect(
            ui.add_break_out)
        panel.add_big("dv_crop", "Crop",
                      "Click a view, then two corners: only what is inside "
                      "is kept").clicked.connect(ui.add_crop)
        panel.add_small("dv_unbreak", "Remove Breaks",
                        "The selected view whole again: breaks, break outs "
                        "and crop"
                        ).clicked.connect(ui.remove_breaks)

        panel = place.add_panel("Sketch")
        panel.add_big("sketch", "Start\nSketch",
                      "Then click a view to sketch on it, or the sheet"
                      ).clicked.connect(ui.start_sketch)

        panel = place.add_panel("Sheets")
        panel.add_big("new_sheet", "New Sheet").clicked.connect(ui.new_sheet)
        panel.add_small("sheet_setup", "Sheet Setup",
                        "Size, border and title block"
                        ).clicked.connect(ui.sheet_setup)
        panel.add_small("suppress_sheet", "Suppress Sheet",
                        "Leave the sheets picked in the browser out of the "
                        "PDF, the print and the count, or bring them back. "
                        "Drawing States in the browser keep several sets"
                        ).clicked.connect(ui.suppress_selected)
        panel.add_small("drawing_state", "New Drawing State",
                        "A set of sheets of its own, as a model state is to "
                        "a part: parts only, assemblies only, any you like"
                        ).clicked.connect(lambda: ui.state_action("new"))
        panel.add_small("duplicate", "Duplicate").clicked.connect(
            ui.duplicate_sheet)
        panel.add_small("delete_sheet", "Delete Sheet").clicked.connect(
            ui.delete_sheet)

        annotate = r.add_tab(TAB_ANNOTATE)
        panel = annotate.add_panel("Dimension")
        panel.add_big("dimension", "Dimension",
                      "Pick a line, circle or points on a view, then place"
                      ).clicked.connect(ui.start_dimension)
        panel.add_small("dim_baseline", "Baseline",
                        "Every pick measured from the first: click them in "
                        "turn, right-click Continue, then place the set"
                        ).clicked.connect(
            lambda: ui.start_dimension_set("baseline"))
        panel.add_small("dim_ordinate", "Ordinate",
                        "Distances from an origin: click it, then the rest, "
                        "right-click Continue, then place the set"
                        ).clicked.connect(
            lambda: ui.start_dimension_set("ordinate"))
        panel.add_small("dim_chain", "Chain",
                        "Each pick to the next, in a row: click them, "
                        "right-click Continue, then place the set"
                        ).clicked.connect(
            lambda: ui.start_dimension_set("chain"))
        panel.add_small("auto_dimension", "Auto Dimension",
                        "Overall sizes, hole positions from the corner and "
                        "a note per hole size, on the picked view (or every "
                        "base view)").clicked.connect(
            lambda: ui.auto_dimension())

        panel = annotate.add_panel("Feature Notes")
        panel.add_big("an_hole", "Hole and\nThread",
                      "Click a hole, then where its note goes: its size, "
                      "THRU or depth, counterbore and how many"
                      ).clicked.connect(ui.add_hole_note)
        panel.add_small("weld_symbols", "Auto Welds",
                        "Pick a view of a frame: a fillet weld symbol at "
                        "every joint"
                        ).clicked.connect(lambda: ui.add_weld_symbols())

        panel = annotate.add_panel("Text")
        panel.add_big("an_text", "Text",
                      "Click where it goes, then write it, with properties "
                      "from the model if wanted").clicked.connect(ui.add_note)
        panel.add_big("an_leader", "Leader\nText",
                      "Click what the arrow points at, then where the text "
                      "goes").clicked.connect(ui.add_leader_text)

        panel = annotate.add_panel("Symbols")
        panel.add_small("an_centreline", "Centerline",
                        "Click two points for a centre line between them"
                        ).clicked.connect(ui.add_centreline)
        panel.add_small("an_centremark", "Center Mark",
                        "Click a circle or an arc to mark its centre"
                        ).clicked.connect(ui.add_centre_mark)
        panel.add_small("an_autocentre", "Automated Centerlines",
                        "Centre marks and lines on the round features of the "
                        "views you tick"
                        ).clicked.connect(ui.pick_centrelines)
        panel.add_small("an_bisector", "Centerline Bisector",
                        "Click two lines for the centre line between them"
                        ).clicked.connect(ui.add_bisector)
        panel.add_small("an_surface", "Surface",
                        "Surface texture: click the edge, then its "
                        "roughness and how it is made"
                        ).clicked.connect(
            lambda: ui.add_symbol_tool("surface"))
        panel.add_small("an_fcf", "Feature Control Frame",
                        "GD&T: click the feature, then its tolerance and "
                        "datums").clicked.connect(
            lambda: ui.add_symbol_tool("fcf"))
        panel.add_small("an_datum", "Datum Identifier",
                        "Click the edge or face that is the datum, then "
                        "its letter").clicked.connect(
            lambda: ui.add_symbol_tool("datum"))
        panel.add_small("an_weld", "Weld Symbol",
                        "A weld symbol: click the joint, then the weld, "
                        "its size and length").clicked.connect(
            lambda: ui.add_symbol_tool("weld"))
        panel.add_small("gdt_check", "GD&T Check",
                        "Every frame's datums there, form tolerances "
                        "inside the sizes, the bonus at MMC"
                        ).clicked.connect(lambda: ui.check_gdt())

        panel = annotate.add_panel("Retrieve")
        panel.add_big("retrieve", "Retrieve",
                      "Bring the part's own model dimensions and notes onto "
                      "a view: click the view, then tick which"
                      ).clicked.connect(ui.retrieve_model_annotations)

        panel = annotate.add_panel("Sketch")
        panel.add_big("sketch", "Start\nSketch",
                      "Then click a view to sketch on it, or the sheet"
                      ).clicked.connect(ui.start_sketch)
        panel.add_big("insert_image", "Insert\nImage",
                      "Put a picture on the sheet: a logo, a photo, a "
                      "rendering. Drag it into place and size it by its "
                      "corners. For a logo on every sheet, double-click "
                      "the title block and Insert Image there"
                      ).clicked.connect(ui.insert_image)

        panel.add_small("own_symbol", "My Symbols",
                        "Your own symbols: draw one with Start Sketch, keep "
                        "it under a name, and stamp it on any drawing"
                        ).clicked.connect(ui.own_symbols)

        panel = annotate.add_panel("Table")
        panel.add_big("parts_list", "Parts\nList",
                      "List what the assembly on this sheet is made of"
                      ).clicked.connect(ui.place_parts_list)
        panel.add_small("general_table", "Table",
                        "A table of anything: typed in, pasted from a "
                        "spreadsheet or opened from a CSV file"
                        ).clicked.connect(ui.place_table)
        panel.add_small("hole_table", "Hole Table",
                        "Click the corner of a view the holes are measured "
                        "from: every hole seen end on, tagged, with where "
                        "it is and its size"
                        ).clicked.connect(ui.start_hole_table)
        panel.add_small("bend_table", "Bend Table",
                        "Pick a view of a sheet metal part: its bends in "
                        "the order a brake does them, beside it"
                        ).clicked.connect(lambda: ui.add_bend_table())
        panel.add_big("balloon", "Balloon",
                      "One item number on the selected view"
                      ).clicked.connect(ui.add_balloon)
        panel.add_small("auto_balloon", "Auto Balloon",
                        "A balloon on every component of the selected view"
                        ).clicked.connect(ui.auto_balloon)
        panel.add_small("arrange_balloons", "Arrange Balloons",
                        "The selected view's balloons in two tidy columns, "
                        "no leader crossing another"
                        ).clicked.connect(lambda: ui.arrange_balloons())

        panel = annotate.add_panel("Revision")
        panel.add_big("revision_table", "Revision",
                      "The revision table, in the top right of the sheet: "
                      "its history, and Add Revision for the next one"
                      ).clicked.connect(ui.place_revision_table)

        tools = r.add_tab(TAB_DRAWING_TOOLS)
        panel = tools.add_panel("Check")
        panel.add_big("check_layout", "Check\nLayout",
                      "Views and framed notes over each other, on every "
                      "page: a manual's or a drawing's"
                      ).clicked.connect(lambda: ui.check_layout())
        panel = tools.add_panel("Options")
        panel.add_small("preferences", "Application Options",
                        "Yours, on this computer").clicked.connect(
            self.edit_preferences)
        panel.add_small("document_settings", "Document Settings",
                        "This drawing's own: units and its standard"
                        ).clicked.connect(self.document_settings)
        panel = tools.add_panel("Output")
        panel.add_big("export_pdf", "Export\nPDF", "Every sheet, at true size"
                      ).clicked.connect(ui.export_pdf)
        panel.add_small("export_dxf", "DXF...").clicked.connect(ui.export_dxf)
        panel.add_small("export_svg", "SVG...").clicked.connect(ui.export_svg)
        panel.add_small("print", "Print...").clicked.connect(
            ui.print_drawing)

        dmanage = r.add_tab(TAB_DRAWING_MANAGE, label="Manage")
        panel = dmanage.add_panel("Update")
        self.drawing_update_button = panel.add_big(
            "update_views", "Update",
            "Redraw every view from the models as they are now")
        self.drawing_update_button.clicked.connect(
            lambda: ui.update_pressed())
        panel = dmanage.add_panel("Styles and Standards")
        panel.add_small("styles_editor", "Styles Editor",
                        "The drawing's line and text styles: line widths, "
                        "text heights, arrows and colours, for dimensions, "
                        "notes, edges and the rest"
                        ).clicked.connect(lambda: ui.edit_styles())
        panel = dmanage.add_panel("Manage")
        panel.add_small("ic_properties", "icProperties",
                        "Title, part number, units, mass and bounding box"
                        ).clicked.connect(self.show_properties)
        panel.add_small("iclogic", "icLogic", "Rules that drive this drawing"
                        ).clicked.connect(self.show_rules)

        # ------------------------------------------------ Annotate (the part)
        annotate = r.add_tab(TAB_MODEL_ANNOTATE, label="Annotate")
        panel = annotate.add_panel("Dimension")
        panel.add_big("dimension", "Dimension",
                      "A dimension on the model: a round edge or face for "
                      "its diameter, a straight edge for its length, or two "
                      "picks for the distance between them"
                      ).clicked.connect(
            lambda: self.model_annotate.start("dim"))
        panel = annotate.add_panel("Feature Notes")
        panel.add_big("an_hole", "Hole / Thread\nNote",
                      "The note a drawing gives a hole, on the model: click "
                      "its bore").clicked.connect(
            lambda: self.model_annotate.start("hole"))
        panel = annotate.add_panel("Geometric Annotations")
        panel.add_big("an_fcf", "Feature\nControl Frame",
                      "What a face, an edge or a bore has to hold: click "
                      "it, then its tolerance and datums").clicked.connect(
            lambda: self.model_annotate.start("frame"))
        panel.add_small("an_datum", "Datum Identifier",
                        "Click the face or the edge that is the datum, "
                        "then its letter").clicked.connect(
            lambda: self.model_annotate.start("datum"))
        panel.add_small("gdt_check", "GD&T Check",
                        "Every datum a frame names is there, and each "
                        "letter given once").clicked.connect(
            lambda: self.model_annotate.check())
        panel = annotate.add_panel("Visibility")
        panel.add_small("view_visible", "Show / Hide",
                        "Show or hide every annotation on this part"
                        ).clicked.connect(
            lambda: self.model_annotate.toggle_all())

        # ------------------------------------------------------- Collaborate
        together = r.add_tab(TAB_COLLABORATE)
        panel = together.add_panel("Comments")
        panel.add_big("comment", "Comment",
                      "Say something about a face, an edge or a corner: it "
                      "is pinned there, kept in the file, and others answer"
                      ).clicked.connect(lambda _=False: self.comments.start())
        panel.add_small("comments", "Comments",
                        "The panel with every comment and its answers"
                        ).clicked.connect(
            lambda _=False: self.comments.toggle_panel())
        panel.add_small("view_visible", "Show / Hide",
                        "Show or hide the pins on the model"
                        ).clicked.connect(
            lambda _=False: self.comments.toggle_pins())
        panel = together.add_panel("Share")
        panel.add_big("project_page", "Project\nPage",
                      "The whole project on one web page to send or print: "
                      "its picture, parts list, files, documents and open "
                      "comments").clicked.connect(
            lambda _=False: self.publisher.project_page())
        panel.add_big("publish", "Publish",
                      "Get this ready for Printables or MakerWorld: a file "
                      "for each part to print, pictures and the text, then "
                      "the site to upload them to").clicked.connect(
            lambda _=False: self.publisher.publish())

        # ----------------------------------------------------------- Inspect
        inspect = r.add_tab(TAB_INSPECT)
        panel = inspect.add_panel("Measure")
        panel.add_big("measure", "Measure", "Measure faces, edges and distances"
                      ).clicked.connect(self.open_measure)
        panel.add_big("ic_properties", "icProperties",
                      "Title, part number, units, mass and bounding box"
                      ).clicked.connect(self.show_properties)
        panel.add_big("update", "Update\nMass",
                      "Work out the physical properties now: of the part, "
                      "or of every part in the assembly"
                      ).clicked.connect(self.update_mass)
        from .inspect6_ui import Inspect6
        self.inspect6 = Inspect6(self)
        self._part_only_panels = []
        self._assembly_only_panels = []
        contents = panel.add_small(
            "contents", "Contents", "What the part holds, 5 kg of filament "
            "on a spool: counted in its mass and centre of gravity")
        contents.clicked.connect(lambda: self.inspect6.contents())
        region = panel.add_small(
            "section_props", "Region Properties",
                        "A cut's or a flat face's area, centroid, second "
                        "moments and section moduli")
        region.clicked.connect(lambda: self.inspect6.section())
        self._part_only_buttons = [contents, region]

        panel = inspect.add_panel("Analyze")
        for icon_name, label, kind, tip in (
                ("zebra", "Zebra", "zebra", "Stripes reflected in the "
                 "surface: smooth where they run on, a crease where they "
                 "kink"),
                ("draft", "Draft", "draft", "Faces with too "
                 "little draft for a mould, and undercuts"),
                ("curvature", "Curvature", "curvature", "How tightly the "
                 "surface bends, convex red to concave blue"),
                ("wall_thickness", "Wall\nThickness", "thickness", "How thick the "
                 "walls are, the thin ones red")):
            panel.add_big(icon_name, label, tip).clicked.connect(
                lambda _=False, k=kind: self.inspect6.analysis(k))
        panel.add_small("compare", "Compare",
                        "This part against an older file of it: what "
                        "changed, its faces new and gone"
                        ).clicked.connect(lambda: self.inspect6.compare())
        self._part_only_panels.append(panel)

        panel = inspect.add_panel("Check")
        self.check_button = panel.add_split([
            ("all", "interference", "Check", "all at once"),
            ("interference", "interference", "Interference",
             "parts that share volume"),
            ("clearance", "clearance", "Clearance", "the gaps between parts"),
            ("sweep", "motion_sweep", "Motion Sweep",
             "drag a part, see what it hits"),
            ("play", "play", "Play", "what each part can still do"),
            ("order", "assembly_order", "Assembly Order",
             "can each part go in"),
            ("fasteners", "fasteners_check", "Fasteners",
             "engagement, washers, heads"),
            ("tool_access", "tool_access", "Tool Access",
             "room for the key"),
            ("tip_over", "tip_over", "Tip-over", "how far before it falls"),
            ("thermal", "thermal", "Thermal",
             "plastic near hot things")],
            "Every check of the assembly together, or one of them")
        self.check_button.chosen.connect(
            lambda k: self.inspect6.check(k))
        self._assembly_only_panels.append(panel)

        panel = inspect.add_panel("Manufacture")
        panel.add_big("make_check", "Can It\nBe Made?",
                      "The part against milling, moulding, laser, plasma, "
                      "waterjet or printing: what stands in the way, shown "
                      "on the part").clicked.connect(
            lambda: self.inspect6.make())
        self._part_only_panels.append(panel)

        panel = inspect.add_panel("Calculate")
        panel.add_big("hand_checks", "Hand\nChecks",
                      "A snap fit, a beam, bolts in shear, a bearing's life"
                      ).clicked.connect(lambda: self.inspect6.hand_checks())
        panel.add_big("stackup", "Tolerance\nStack-up",
                      "What a gap can come out as when every size in it is "
                      "off by its tolerance: worst case, statistical, and "
                      "the size it is down to"
                      ).clicked.connect(lambda: self.inspect6.stackup())

        panel = inspect.add_panel("Selection Filter")
        for key, icon_name, label in (("solid", "select_body", "Body"),
                                      ("face", "select_face", "Face"),
                                      ("edge", "select_edge", "Edge"),
                                      ("vertex", "select_vertex", "Vertex")):
            b = panel.add_small(icon_name, label, checkable=True)
            b.clicked.connect(lambda _=False, k=key: self.set_pick_mode(k))

        # ------------------------------------------- Tools, a model's
        tools = r.add_tab(TAB_TOOLS, label="Tools")
        panel = tools.add_panel("Measure")
        panel.add_big("measure", "Measure", "Measure faces, edges and distances"
                      ).clicked.connect(self.open_measure)
        panel = tools.add_panel("Material and Appearance")
        panel.add_big("adjust_look", "Adjust",
                      "Adjust the appearance: colour, texture and bump, seen "
                      "on the model as you change them"
                      ).clicked.connect(self.adjust_appearance)
        panel = tools.add_panel("Options")
        panel.add_big("preferences", "Application\nOptions",
                      "Yours, on this computer: who you are, the "
                      "Templates folder, colours, the mouse"
                      ).clicked.connect(self.edit_preferences)
        panel.add_big("document_settings", "Document\nSettings",
                      "This file's own: its units and how it is looked "
                      "at, kept in it and in templates made from it"
                      ).clicked.connect(self.document_settings)

        # ------------------------------------------------------------ Manage
        manage = r.add_tab(TAB_MANAGE)
        panel = manage.add_panel("Parameters")
        panel.add_big("params", "Parameters", "Named parameters (Ctrl+P)"
                      ).clicked.connect(self.edit_parameters)
        panel.add_big("customize", "Customize",
                      "The few values anyone may change, on sliders and "
                      "lists, the model following"
                      ).clicked.connect(self.customize)
        panel.add_big("iclogic", "icLogic",
                      "Rules that drive this document"
                      ).clicked.connect(self.show_rules)
        panel.add_big("code", "Code\nFeature",
                      "A feature whose solid a script builds: stairs, "
                      "railings, anything a loop can describe"
                      ).clicked.connect(self.new_code_feature)
        panel.add_big("why", "Why",
                      "What each feature is there for, in one list: written "
                      "by agents as they build, and by you"
                      ).clicked.connect(self.show_why)

        panel = manage.add_panel("Machining")
        panel.add_big("milling_3d", "3D\nMilling",
                      "Toolpaths for a CNC mill: setups, roughing, "
                      "waterline and raster finishing, played back on the "
                      "part, G-code out").clicked.connect(self.show_milling)
        panel.add_big("machine", "Machine",
                      "Connect to a CNC machine (USB, network, or a "
                      "simulated one), jog it and run a program"
                      ).clicked.connect(self.show_machine)

        from ..core import printfeatures as pf
        from ..core import printjoints as pj
        from ..core.facepattern import FacePatternFeature

        def printed(panel, rows, big=()):
            for icon, label, tip, cls in rows:
                add = panel.add_big if label in big else panel.add_small
                caption = {"Split for Bed": "Split\nfor Bed",
                           "Joint Between Bodies": "Joint\nBetween Bodies"
                           }.get(label, label) if label in big else label
                made = add(icon, caption, tip)
                if "\n" in caption:
                    made.setMaximumWidth(120)
                made.clicked.connect(
                    lambda _c=False, k=cls: self.new_print_feature(k))

        from .workspace_ui import add_button
        add_button(self, print_tab)
        panel = print_tab.add_panel("Prepare")
        panel.add_big("print_check", "Print\nCheck",
                      "Fit, overhangs, bridges, thin walls, which way up, "
                      "time and filament; plates as 3MF, and a batch over "
                      "all three printers").clicked.connect(
            self.show_print_check)
        printed(panel, (
            ("split", "Split for Bed", "Cut a part too big for the "
             "printer into pieces that fit, with pins", pf.BedSplitFeature),
            ("hole", "Coupon", "A calibration coupon: holes or pegs "
             "round a size, labelled, to find a fit", pf.CouponFeature)),
            big=("Split for Bed",))
        panel.add_small("teardrop", "Teardrop",
                        "Holes lying on their side get a 45 degree point, "
                        "so they print without a sagging top"
                        ).clicked.connect(
            lambda: self.new_feature(TeardropFeature))

        panel = print_tab.add_panel("Shape")
        printed(panel, (
            ("hole", "Lightening", "Windows through a plate, with a "
             "minimum web", pf.LighteningFeature),
            ("face_pattern", "Face Pattern", "Hexagons, Voronoi and other "
             "cells over a flat or curved face: cut through, sunk or raised",
             FacePatternFeature),
            ("rib", "Rib", "A stiffening rib along sketch lines, down "
             "to the next face", pj.RibFeature),
            ("extrude", "Boss", "A screw post with ribs round its foot, "
             "at a sketch's points", pf.BossFeature),
            ("rest", "Rest", "A raised pad or a sunk pocket the shape of "
             "a sketch", pj.RestFeature),
            ("pattern", "Grill", "Vent slots, or a living hinge",
             pf.GrillFeature),
            ("shell", "Lip", "Lip and groove round a case's rim",
             pf.LipFeature),
            ("knurl", "Knurl", "Straight or diamond grooves round a "
             "round face, for grip", pj.KnurlFeature)))

        panel = print_tab.add_panel("Clips and Hinges")
        printed(panel, (
            ("extrude", "Snap Fit", "Cantilever hooks at a sketch's "
             "points", pf.SnapFitFeature),
            ("revolve", "Hinge", "A hinge that prints assembled",
             pf.HingeFeature),
            ("twist_lock", "Twist Lock", "A bayonet: lugs and the L "
             "slots they turn into, at a sketch's points",
             pj.TwistLockFeature),
            ("tbolt_pocket", "T-Bolt Pocket", "A bolt's hole with a "
             "pocket for its head, open to slide it in",
             pj.TBoltPocketFeature)))

        panel = print_tab.add_panel("Joints")
        printed(panel, (
            ("finger_joint", "Joint Between Bodies", "Fingers, tabs, "
             "dovetails or a twist lock where two bodies of the part "
             "meet, found by itself", pj.BodyJointFeature),
            ("tab_slot", "Tab and Slot", "Tabs on one part, slots with "
             "a fit in the other, along sketch lines", pj.TabSlotFeature),
            ("dovetail", "Dovetail", "A dovetail tongue or groove along "
             "sketch lines", pj.DovetailFeature),
            ("finger_joint", "Finger Joint", "Box joint fingers along a "
             "plate's edge", pj.FingerJointFeature)),
            big=("Joint Between Bodies",))

        panel = print_tab.add_panel("Output")
        panel.add_small("material", "Body Colours",
                        "A colour per solid: a multi-material print's "
                        "filaments, and the colours the STEP and 3MF carry; "
                        "and solids that are infill areas or support "
                        "blockers"
                        ).clicked.connect(self.show_body_colours)
        panel.add_small("export_all", "Export All",
                        "STEP, STL, 3MF, a plate's DXF and the parts list "
                        "into one folder, at once").clicked.connect(
            self.show_export_all)

        panel = manage.add_panel("Library")
        panel.add_big("library", "Add to\nLibrary",
                      "File this part in one of your library folders, with "
                      "a category and words to find it by, so Place from "
                      "Library finds it by need").clicked.connect(
            lambda: self.add_to_library())
        panel.add_big("frame_library", "Part\nFamily",
                      "One part in many sizes: choose what varies, fill in "
                      "a table, and place any size from your library"
                      ).clicked.connect(lambda: self.make_part_family())

        panel = manage.add_panel("Versions")
        panel.add_big("versions", "Versions",
                      "Check In this file, its history, and branches to try "
                      "things on").clicked.connect(self.show_versions)

        panel = manage.add_panel("Update")
        panel.add_big("rollback", "Roll to\nEnd", "Rebuild the whole tree"
                      ).clicked.connect(lambda: self.set_rollback(None))
        panel.add_small("update_views", "Update Links", self.LINKS_TIP
                        ).clicked.connect(self.update_links)
        panel.add_small("undo", "Undo", "Ctrl+Z").clicked.connect(self.undo)
        panel.add_small("redo", "Redo", "Ctrl+Y").clicked.connect(self.redo)
        panel.add_small("delete", "Delete Feature").clicked.connect(
            self.delete_selected_feature)

        manage.arrange("Update", "Parameters")

        # ---------------------------------------------- Manage, an assembly's
        asm_manage = r.add_tab(TAB_ASM_MANAGE, label="Manage")
        panel = asm_manage.add_panel("Productivity")
        panel.add_big("save_replace", "Save and\nReplace",
                      "Save this component's file under a new name and "
                      "point the assembly at the copy"
                      ).clicked.connect(
            lambda: self.assembly_ui.save_and_replace())

        panel.add_small("representations", "Representations",
                        "Positional representations: the assembly's "
                        "positions kept by name (also in the tree)"
                        ).clicked.connect(
            lambda _c=False: self.assembly_ui.tools.representations())

        panel = asm_manage.add_panel("Manage")
        panel.add_big("bom", "Bill of\nMaterials",
                      "What the assembly is made of: its parts, counted, "
                      "with their properties to read and change"
                      ).clicked.connect(self.show_bom)
        panel.add_small("update_views", "Update All",
                        "Reload every component from disk"
                        ).clicked.connect(self.reload_components)
        panel.add_small("update_views", "Update Links", self.LINKS_TIP
                        ).clicked.connect(self.update_links)
        panel.add_small("params", "Parameters", "Named parameters (Ctrl+P)"
                        ).clicked.connect(self.edit_parameters)
        panel.add_small("ic_properties", "icProperties",
                        "Title, part number, units, mass and bounding box"
                        ).clicked.connect(self.show_properties)
        panel.add_small("iclogic", "icLogic", "Rules that drive this assembly"
                        ).clicked.connect(self.show_rules)


        # ----------------------------------------------------------- Plugins
        r.add_tab(TAB_PLUGINS)
        self._plugin_tabs = []
        try:
            from .plugins_ui import build_tabs
            build_tabs(self)
        except Exception as exc:                        # noqa: BLE001
            print("plugins:", exc)

        # -------------------------------------------------------------- View
        self._build_studio(r)
        view = r.add_tab(TAB_VIEW)
        panel = view.add_panel("Navigate")
        panel.add_big("fit", "Fit All", "Zoom to the whole model (Home)"
                      ).clicked.connect(lambda: self.navigate_view("fit"))
        panel.add_big("iso", "Home", "Home view (F6): the isometric, or "
                      "wherever Home was set").clicked.connect(
            lambda: self.navigate_view("home"))
        panel.add_small("front", "Front").clicked.connect(
            lambda: self.viewport.set_view("front"))
        panel.add_small("top", "Top").clicked.connect(
            lambda: self.viewport.set_view("top"))
        panel.add_small("right", "Right").clicked.connect(
            lambda: self.viewport.set_view("right"))
        for icon, title, action, shortcut in (
                ("normal_to", "Look At", "look_at", "Page Up"),
                ("fit", "Zoom Selected", "zoom_selected", "End"),
                ("undo", "Previous View", "previous", "F5"),
                ("redo", "Next View", "next", "Shift+F5")):
            panel.add_small(icon, title, f"{title} ({shortcut})").clicked.connect(
                lambda checked=False, cmd=action: self.navigate_view(cmd))

        # One visual style at a time, picked from a list under one button,
        # as Inventor's Visual Style is: four toggles that could all be on
        # at once said nothing about which one the view was in.
        panel = view.add_panel("Appearance")
        self.style_button = panel.add_split(
            [("shaded_edges", "shaded_edges", "Shaded", "with Edges"),
             ("shaded", "shaded", "Shaded", "no edges"),
             ("wireframe", "wireframe", "Wireframe", "edges only"),
             ("xray", "xray", "X-Ray", "see through"),
             ("realistic", "render", "Realistic", "shadows, glass")],
            "Visual style of the model")
        self.style_button.set_current(self.viewport.display_mode)
        self.style_button.chosen.connect(self.set_visual_style)
        render = panel.add_big("render", "Render",
                               "A quick ray traced picture of the model")
        render.clicked.connect(self.render_picture)

        self.adjust_btn = panel.add_small(
            "adjust_look", "Adjust",
            "Adjust the appearance: colour, texture and bump, seen on the "
            "model as you change them")
        self.adjust_btn.clicked.connect(self.adjust_appearance)
        self.light_button = panel.add_split(
            [("default", "render", "Lighting", "Default"),
             ("soft", "shaded", "Soft", "Diffuse lighting"),
             ("contrast", "render", "Contrast", "Directional lighting")],
            "Lighting Styles for this tab")
        self.light_button.chosen.connect(self._lighting)
        self.ortho_btn = panel.add_small("ortho", "Orthographic", checkable=True)
        self.ortho_btn.setChecked(True)
        self.perspective_btn = panel.add_small("iso", "Perspective", checkable=True)
        self.perspective_btn.setToolTip("Perspective • Right-click for field of view")
        self.perspective_btn.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.perspective_btn.customContextMenuRequested.connect(self._choose_fov)
        self.perspective_btn.toggled.connect(lambda on: self.ortho_btn.setChecked(not on))
        self.ortho_btn.toggled.connect(self._project_view)
        self.ortho_btn.toggled.connect(self._keep_projection)
        self.shadow_btn = panel.add_small("render", "Object Shadows",
                                          "Cast shadows in Realistic visual style", checkable=True)
        self.shadow_btn.setChecked(True)
        self.shadow_btn.toggled.connect(self._shadows)
        panel = view.add_panel("Visibility")
        self.origin_btn = panel.add_small("origin", "Origin", checkable=True)
        self.origin_btn.setChecked(True)
        self.origin_btn.toggled.connect(self.viewport.set_show_origin)
        self.section_btn = panel.add_small(
            "section", "Section View",
            "Cut the view open at a flat face or a plane", checkable=True)
        self.section_btn.toggled.connect(self._toggle_section)
        section_ui.dress(self)
        from ..core import prefs as _user_prefs
        head = "Separate Colors"
        self.separate_btn = panel.add_split([
            ("unique_component", "sep_unique_component", head,
             "Unique Component", "For Each Unique Top-level Component",
             "the same component, the same colour"),
            ("component", "sep_component", head, "Component",
             "For Each Top-level Component", "every one its own colour"),
            ("unique_part", "sep_unique_part", head, "Unique Part",
             "For Each Unique Part", "sub-assemblies opened"),
            ("part", "sep_part", head, "Part", "For Each Part",
             "every one its own colour"),
            ("unique_body", "sep_unique_body", head, "Unique Body",
             "For Each Unique Body", "the bodies inside each part"),
            ("body", "sep_body", head, "Body", "For Each Body",
             "every body of every part")],
            "Display Separate Colors: tell parts or bodies apart by a "
            "colour each. Only on screen; their appearances stay",
            toggles=True)
        self.separate_btn.chosen.connect(self.set_separate_colours)
        self.separate_part_btn = panel.add_big(
            "sep_body", "Separate\nColors",
            "Display Separate Colors: a colour for each body of the part. "
            "Only on screen; its appearances stay", checkable=True)
        self.separate_part_btn.clicked.connect(
            lambda: self.set_separate_colours(
                "body" if self.separate_part_btn.isChecked() else ""))
        self.cog_btn = panel.add_small(
            "tip_over", "Centre of Gravity",
            "Show where the centre of gravity is; it stays on, and moves "
            "as the model changes", checkable=True)
        self.cog_btn.setChecked(bool(_user_prefs.prefs().show_cog))
        self.cog_btn.toggled.connect(self.set_show_cog)
        frame = panel.add_small("frame_time", "Frame Time",
                                "Show how long each frame takes to draw, "
                                "in the status bar", checkable=True)
        frame.toggled.connect(self.viewport.set_frame_time)
        self.viewport.frame_timed.connect(self._show_frame_time)

        view.arrange("Visibility", "Appearance", "Navigate")
        panel = view.panel("Navigate")
        self.spacemouse_btn = panel.add_big(
            "spacemouse", "Space\nMouse", "3Dconnexion settings",
            checkable=True)
        self.spacemouse_btn.clicked.connect(self._spacemouse_clicked)
        from .workspace_ui import add_button
        add_button(self, view)
        # built in the order that suits the building; shown in Inventor's
        r.arrange_tabs((
            TAB_SHEET, TAB_FLAT, TAB_MODEL, TAB_SKETCH, TAB_SKETCH3D,
            TAB_PRINT, TAB_MODEL_ANNOTATE,
            TAB_ASSEMBLE, TAB_DESIGN, TAB_ASM_MODEL, TAB_FRAME, TAB_EXPLODE,
            TAB_CAM, TAB_DRAWING, TAB_ANNOTATE, TAB_DRAWING_TOOLS,
            TAB_DRAWING_MANAGE, TAB_INSPECT, TAB_TOOLS, TAB_MANAGE,
            TAB_ASM_MANAGE, TAB_VIEW, TAB_ENVIRONMENTS, TAB_STUDIO,
            TAB_SIMULATION, TAB_AIRFLOW, TAB_MOTION,
            TAB_PLUGINS, TAB_COLLABORATE))

    def update_mass(self) -> None:
        """Inventor's Update for physical properties."""
        from ..core import units as unitlib
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            if self.in_assembly and self.assembly is not None:
                props = self.assembly_ui.update_mass()
                target = self.assembly
            elif self.in_part and self.document.shape is not None:
                props = self.document.mass_properties()
                target = self.document
            else:
                return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.properties.update_from(self._material_target()
                                    if not self.in_assembly else target)
        if hasattr(self, "doc_properties"):
            try:
                self.doc_properties.update_from(target)
            except Exception:
                pass
        self.draw_cog()
        if props:
            unit = unitlib.known(getattr(target, "units", "mm") or "mm")
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Mass updated: %s." % unitlib.mass_text(props["mass_g"],
                                                         unit, 4))

    def set_visual_style(self, key: str) -> None:
        """Shaded with edges, shaded, wireframe or X-ray: one of them, kept
        with the file on screen, so it opens that way again."""
        self.viewport.set_display_mode(key)
        button = getattr(self, "style_button", None)
        if button is not None and button.current != key:
            button.set_current(key)
        setup = self._view_setup()
        if setup is not None and not self.in_drawing:
            setup.style = key

    def _remember_view(self):
        """Only commit the preceding gesture if it actually moved the camera."""
        import math
        tab = self.session.active
        if not tab or self.in_drawing or self.in_cam or self.viewport.plane_mode:
            return
        now = self.viewport.camera_state()
        if not now:
            return
        now = (*now[:5], tab.fov)
        old = tab.view_anchor
        if old and (old[4:] != now[4:] or any(
                not math.isclose(x, y, abs_tol=1e-8)
                for x, y in zip((*old[0], *old[1], *old[2], old[3]),
                                (*now[0], *now[1], *now[2], now[3])))):
            tab.view_past.append(old)
            del tab.view_past[:-32]
            tab.view_future.clear()
        tab.view_anchor = now

    def navigate_view(self, command):
        vp = self.viewport
        tab = self.session.active
        if command in ("home", "fit") and (not tab or self.in_cam or vp.plane_mode):
            if command == "home":
                self.go_home()
            else:
                vp.fit_all(animate=True)
            return True
        if not tab or self.in_drawing or self.in_cam or vp.plane_mode:
            return False
        vp.finish_animation()
        self._remember_view()
        if command in ("previous", "next"):
            src, dst = tab.view_past, tab.view_future
            if command == "next":
                src, dst = dst, src
            if not src or not tab.view_anchor:
                return False
            tab.fov = src[-1][5]
            vp.set_fov(tab.fov)
            if not vp.restore_camera(src[-1][:5]):
                return False
            dst.append(tab.view_anchor)
            src.pop()
            tab.view_anchor = (*vp.camera_state(), tab.fov)
            self.ortho_btn.setChecked(vp.is_orthographic())
            vp._wheel_stamp = 0
        elif command == "home":
            self.go_home()
        elif command == "fit":
            vp.fit_all(animate=True)
        elif command == "zoom_selected":
            if not vp.zoom_selected():
                self.status_message.setText("Select geometry to zoom to.")
                return False
        elif command == "look_at":
            if vp.selected_faces():
                self.normal_to_selected_face()
            else:
                vp.set_nav_mode("look_at")
        else:
            return False
        return True

    def _choose_fov(self, *_):
        if not self.viewport.camera_state() or self.viewport.plane_mode:
            return
        value, ok = QtWidgets.QInputDialog.getDouble(
            self, "Perspective", "Vertical field of view (degrees)",
            self.viewport.view.Camera().FOVy(), 10, 100, 1)
        if ok:
            self._remember_view()
            self.set_view_fov(value)

    def set_view_fov(self, value):
        self.ortho_btn.setChecked(False)
        self.viewport.set_fov(value)
        if self.session.active:
            self.session.active.fov = value

    def _lighting(self, key):
        self.viewport.set_lighting(key)
        self.light_button.set_current(key)
        if self.session.active:
            self.session.active.lighting = key

    def _shadows(self, enabled):
        self.viewport.set_object_shadows(enabled)
        if self.session.active:
            self.session.active.object_shadows = enabled

    def _project_view(self, ortho):
        self._remember_view()
        self.viewport.set_projection(ortho)
        with QtCore.QSignalBlocker(self.perspective_btn):
            self.perspective_btn.setChecked(not ortho)

    def _keep_projection(self, orthographic: bool) -> None:
        """Orthographic or perspective, kept with the file on screen."""
        setup = self._view_setup()
        if setup is not None and not self.in_drawing \
            and not getattr(self, "_activating", False):
            setup.orthographic = bool(orthographic)

    def _show_as_kept(self) -> None:
        """The file on screen looked at the way it was saved: its visual
        style and its projection, or the stock ones for a file older than
        them.  A new file takes them from its template."""
        setup = self._view_setup()
        if setup is None or self.in_drawing:
            return
        style = setup.style or "shaded_edges"
        if self.viewport.display_mode != style:
            self.viewport.set_display_mode(style)
        button = getattr(self, "style_button", None)
        if button is not None and button.current != style:
            button.set_current(style)
        ortho = True if setup.orthographic is None else setup.orthographic
        if self.ortho_btn.isChecked() != ortho:
            self.ortho_btn.blockSignals(True)
            self.ortho_btn.setChecked(ortho)
            self.ortho_btn.blockSignals(False)
        with QtCore.QSignalBlocker(self.perspective_btn):
            self.perspective_btn.setChecked(not ortho)
        self.viewport.set_projection(ortho)
        tab = self.session.active
        if tab:
            self.viewport.set_fov(tab.fov)
            self._lighting(tab.lighting)
            self.shadow_btn.setChecked(tab.object_shadows)
            state = self.viewport.camera_state()
            tab.view_anchor = (*state, tab.fov) if state else None

    def _build_studio(self, r) -> None:
        """Environments, and Studio's tab while in it, as Inventor's."""
        from .studio_ui import Studio
        self.studio = Studio(self)
        begin = r.add_tab(TAB_ENVIRONMENTS).add_panel("Begin")
        self._studio_button = begin.add_big(
            "studio", "Studio", "Animate the assembly on a "
            "timeline: constraints within their limits, "
            "components, fades and the camera; and render it")
        self._studio_button.clicked.connect(lambda: self.studio.enter())
        tab = r.add_tab(TAB_STUDIO)
        panel = tab.add_panel("Render")
        panel.add_big("render", "Render\nImage", "A picture of the assembly "
                      "as it is shown now").clicked.connect(
            lambda: self.studio.render_image())
        panel.add_big("st_film", "Render\nAnimation", "The timeline as an "
                      "MP4 video, or a picture for each frame"
                      ).clicked.connect(
            lambda: self.studio.render_animation())
        panel = tab.add_panel("Animate")
        panel.add_big("timeline", "Animation\nTimeline", "Show or hide the "
                      "timeline").clicked.connect(
            lambda: self.studio.show_timeline())
        for icon, text, kind, tip in (
                ("st_component", "Components", "component",
                 "Slide components along or turn them about an axis"),
                ("st_fade", "Fade", "fade", "Make components fade away, or "
                 "back"),
                ("st_constraint", "Constraints", "constraint",
                 "Take a constraint from one value to another, within its "
                 "limits: whatever hangs on it moves along"),
                ("st_parameter", "Parameters", "parameter",
                 "Take one of the assembly's parameters from one value to "
                 "another"),
                ("st_explode", "Exploded View", "explode",
                 "Pull the assembly apart as one of its exploded views, or "
                 "put it together"),
                ("st_camera", "Camera", "camera",
                 "Move the camera to another view, or round the model")):
            panel.add_small(icon, text, tip).clicked.connect(
                lambda _c=False, k=kind: self.studio.animate(k))
        panel = tab.add_panel("Manage")
        panel.add_small("new", "New Animation", "Another animation of this "
                        "assembly").clicked.connect(
            lambda: self.studio.new())
        panel.add_small("rename", "Rename", "Rename the animation shown"
                        ).clicked.connect(lambda: self.studio.rename())
        panel.add_small("delete", "Delete Animation", "Delete the animation "
                        "shown").clicked.connect(
            lambda: self.studio.delete_animation())
        panel = tab.add_panel_right("Exit")
        panel.add_big("finish", "Finish\nStudio", "Back to the assembly, "
                      "everything where it was").clicked.connect(
            lambda: self.studio.leave())
        self._build_simulation(r, begin)

    def _build_simulation(self, r, begin) -> None:
        """Static simulation, an environment like Studio."""
        from .simulation_ui import ICONS, WHAT, Simulation
        from ..simulation import study as core
        sim = self.simulation = Simulation(self)
        begin.add_big("simulation", "Strength\nand More", "Is it strong "
                      "enough, how long will it last, does it survive a "
                      "drop, how hot does it get: say what holds it and "
                      "what pushes, and see"
                      ).clicked.connect(lambda: sim.enter())
        tab = r.add_tab(TAB_SIMULATION)
        panel = tab.add_panel("Manage")
        panel.add_big("new", "Create\nStudy", "Another study of this model"
                      ).clicked.connect(lambda: sim.new())
        panel.add_small("rename", "Rename", "Rename the study"
                        ).clicked.connect(lambda: sim.rename())
        panel.add_small("delete", "Delete Study", "Delete the study shown"
                        ).clicked.connect(lambda: sim.delete_study())
        for title, kinds in (("Constraints", core.CONSTRAINTS),
                             ("Loads", core.LOADS), ("Heat", core.HEATS)):
            panel = tab.add_panel(title)
            sim.groups.append(panel)
            for i, kind in enumerate(kinds):
                add = panel.add_big if not i or title == "Heat" \
                    else panel.add_small
                button = add(ICONS[kind], core.LABELS[kind], WHAT[kind])
                button.clicked.connect(lambda _c=False, k=kind: sim.add(k))
                if kind in core.ONLY:
                    sim.only[kind] = button
            if title == "Loads":
                panel.add_small("sim_gravity", "Gravity", "The model's own "
                                "weight, and which way is down"
                                ).clicked.connect(lambda: sim.gravity())
        panel = tab.add_panel("Mesh")
        panel.add_big("sim_mesh", "Mesh\nSettings", "How fine the model is "
                      "divided, and whether to go finer until the answer "
                      "settles").clicked.connect(lambda: sim.settings())
        panel = tab.add_panel("Solve")
        panel.add_big("sim_run", "Simulate", "Work it out"
                      ).clicked.connect(lambda: sim.simulate())
        panel = tab.add_panel("Result")
        panel.add_big("sim_result", "Show\nResult", "The colours, or the "
                      "model as it is").clicked.connect(
            lambda: sim.toggle_result())
        panel = tab.add_panel_right("Exit")
        panel.add_big("finish", "Finish\nSimulation", "Back to the model"
                      ).clicked.connect(lambda: sim.leave())
        self._build_airflow(r, begin)
        self._build_motion(r, begin)
        from .free_ui import Free
        self.free = Free(self)
        button = begin.add_big("free_mode", "Free\nMode", "Let an assembly "
                               "go and pull its parts about with the mouse",
                               checkable=True)
        button.clicked.connect(lambda: self.free.toggle())
        self.free.buttons = [self.free_button, button]
        self.simulations = [self.simulation, self.airflow, self.motion,
                            self.free]

    def _build_airflow(self, r, begin) -> None:
        """Airflow through an enclosure, beside Static Simulation."""
        from .airflow_ui import ICONS, WHAT, Airflow
        from ..simulation import airflow as core
        flow = self.airflow = Airflow(self)
        begin.add_big("airflow", "Airflow", "Where the air goes inside an "
                      "enclosure: say where the fans and vents are, and see "
                      "which corners it never reaches"
                      ).clicked.connect(lambda: flow.enter())
        tab = r.add_tab(TAB_AIRFLOW)
        panel = tab.add_panel("Manage")
        panel.add_big("new", "Create\nStudy", "A copy of this study to "
                      "change and compare").clicked.connect(
            lambda: flow.new())
        panel.add_small("rename", "Rename", "Rename the study"
                        ).clicked.connect(lambda: flow.rename())
        panel.add_small("delete", "Delete Study", "Delete the study shown"
                        ).clicked.connect(lambda: flow.delete_study())
        panel = tab.add_panel("Openings")
        for kind in (core.BLOWER, core.OPENING):
            panel.add_big(ICONS[kind], core.LABELS[kind], WHAT[kind]
                          ).clicked.connect(
                lambda _c=False, k=kind: flow.add(k))
        panel = tab.add_panel("Heat")
        panel.add_big(ICONS[core.WARM], "Heat\nSource", WHAT[core.WARM]
                      ).clicked.connect(lambda: flow.add(core.WARM))
        panel = tab.add_panel("Grid")
        panel.add_big("sim_mesh", "Fineness", "How fine the space is "
                      "divided: finer is truer and takes longer"
                      ).clicked.connect(lambda: flow.settings())
        panel = tab.add_panel("Solve")
        panel.add_big("air_run", "Simulate", "Work it out"
                      ).clicked.connect(lambda: flow.simulate())
        panel = tab.add_panel("Result")
        panel.add_big("sim_result", "Show\nResult", "The air, or the model "
                      "as it is").clicked.connect(
            lambda: flow.toggle_result())
        panel = tab.add_panel_right("Exit")
        panel.add_big("finish", "Finish\nAirflow", "Back to the model"
                      ).clicked.connect(lambda: flow.leave())

    def _build_motion(self, r, begin) -> None:
        """An assembly let go: gravity, motors, springs, bumps."""
        from .motion_ui import ICONS, WHAT, Motion
        from ..simulation import motion as core
        go = self.motion = Motion(self)
        begin.add_big("motion", "Motion", "Let an assembly go and watch it: "
                      "gravity, motors, springs, and parts that bump into "
                      "each other").clicked.connect(lambda: go.enter())
        tab = r.add_tab(TAB_MOTION)
        panel = tab.add_panel("Manage")
        panel.add_big("new", "Create\nStudy", "A copy of this study to try "
                      "it another way").clicked.connect(lambda: go.new())
        panel.add_small("rename", "Rename", "Rename the study"
                        ).clicked.connect(lambda: go.rename())
        panel.add_small("delete", "Delete Study", "Delete the study shown"
                        ).clicked.connect(lambda: go.delete_study())
        panel = tab.add_panel("Make It Move")
        for kind in core.KINDS:
            panel.add_big(ICONS[kind], core.LABELS[kind], WHAT[kind]
                          ).clicked.connect(
                lambda _c=False, k=kind: go.add(k))
        panel = tab.add_panel("World")
        panel.add_big("mot_world", "Surroundings", "Which way is down, the "
                      "floor, and how things rub and bounce"
                      ).clicked.connect(lambda: go.settings())
        panel = tab.add_panel("Solve")
        panel.add_big("mot_run", "Simulate", "Let it go"
                      ).clicked.connect(lambda: go.simulate())
        panel = tab.add_panel("Result")
        panel.add_big("sim_result", "Show\nResult", "The motion, or the "
                      "model as it is").clicked.connect(
            lambda: go.toggle_result())
        panel = tab.add_panel_right("Exit")
        panel.add_big("finish", "Finish\nMotion", "Back to the assembly"
                      ).clicked.connect(lambda: go.leave())

    def _simulations_changed(self) -> None:
        for study in self.simulations:
            study.model_changed()

    def render_picture(self) -> None:
        """Ray trace what is on screen into a picture, to look at and save."""
        from .render_ui import RenderDialog
        dialog = RenderDialog(self.viewport, self)
        dialog.show()
        dialog.start()

    def _show_frame_time(self, ms: float) -> None:
        label = getattr(self, "status_frame", None)
        if label is None:
            return
        if ms < 0:
            label.setText("")
            label.setVisible(False)
            return
        label.setVisible(True)
        label.setText("%.1f ms  %d fps" % (ms, 1000.0 / ms if ms > 0 else 0))

    def _build_file_menu(self) -> None:
        from .file_menu import Command, Entry, FileMenu
        menu = FileMenu(self)

        def item(icon_name: str, text: str, shortcut: str, slot) -> None:
            # The key hint is drawn into the label rather than set as a real
            # shortcut, so it cannot clash with the application-wide ones.
            label = "%s\t%s" % (text, shortcut) if shortcut else text
            action = menu.addAction(icons.icon(icon_name, 16), label)
            action.setProperty("command", text)
            action.triggered.connect(slot)

        item("new", "New...", "Ctrl+N", self.new_any)
        item("open", "Open...", "Ctrl+O", self.open_document)
        item("doc_drawing", FROM_PART, "", self.create_drawing)
        item("doc_drawing", "Open Drawing", "",
             lambda: self.open_paired_drawing())
        menu.addSeparator()
        item("save", "Save", "Ctrl+S", lambda: self.save_document())
        item("save_as", "Save As...", "Ctrl+Shift+S",
             lambda: self.save_document(as_new=True))
        item("save", "Save All", "", self.save_all)
        item("versions", "Versions...", "", self.show_versions)
        menu.addSeparator()
        item("print", "Print...", "",
             lambda: self.drawing_ui.print_drawing())
        item("doc_close", "Close", "",
             lambda: self.close_entry(self.session.active))
        item("doc_close", "Close All", "", self.close_all)
        item("doc_close", "Close Others", "",
             lambda: self.close_others(self.session.active.key))
        menu.addSeparator()
        item("import", "Import...", "", self.import_geometry)
        item("export", "Export...", "", self.export_geometry)
        item("export", "Drawing Package...", "", self.show_drawing_package)
        item("export", "Pack and Go...", "", self.pack_and_go)
        item("save_as", "Save Copy As Part...", "", self.save_copy_as_part)
        menu.addSeparator()
        item("params", "Parameters...", "Ctrl+P", self.edit_parameters)
        item("properties", "icProperties...", "", self.show_properties)
        item("projects", "Design Assistant...", "",
             self.show_design_assistant)
        item("ai_chat", "AI Chat...", "", self.show_chat)
        item("export_pdf", "Datasheet...", "", self.write_datasheet)
        item("projects", "Projects...", "", self.choose_project)
        item("preferences", "Application Options...", "",
             self.edit_preferences)
        item("view_visible", "Quick Setup...", "", self.quick_setup)
        item("properties", "Document Settings...", "",
             self.document_settings)
        item("check_updates", "Check for Updates...", "",
             lambda: self.updater.check(quiet=False))
        asks = menu.addAction("Check for Updates at Start")
        asks.setProperty("command", "Check for Updates at Start")
        asks.setCheckable(True)
        asks.setChecked(self.updater.enabled)
        asks.toggled.connect(self.updater.set_enabled)
        from .news_ui import news_enabled, set_news_enabled
        shown = menu.addAction("Show News from InventCraft")
        shown.setProperty("command", "Show News from InventCraft")
        shown.setCheckable(True)
        shown.setChecked(news_enabled())
        shown.toggled.connect(set_news_enabled)
        item("file", "About %s..." % APP_NAME, "", self.show_about)
        item("template", "Save as Template...", "",
             self.save_as_template)
        menu.addSeparator()
        item("exit", "Exit", "", self.close)

        # as Inventor has them: the everyday ones large, and the rest each
        # behind the one it goes with
        menu.commands = [
            Command("new", "New", "New...", (
                Entry("doc_part", "Part", "One piece, from sketches and "
                      "features", self.new_document),
                Entry("doc_assembly", "Assembly", "Parts put together",
                      self.new_assembly),
                Entry("doc_drawing", "Drawing", "Views and dimensions on a "
                      "sheet", self.new_drawing),
                Entry("doc_cam", "CAM", "Toolpaths for a machine",
                      self.new_cam),
                Entry("doc_drawing", FROM_PART, "Its first view ready to "
                      "put on the sheet", FROM_PART))),
            Command("open", "Open", "Open...", (
                Entry("open", "Open", "A document of InventCraft",
                      "Open..."),
                Entry("doc_drawing", "Open Drawing", "The one of the same "
                      "name, in the same folder", "Open Drawing"),
                Entry("import", "Import", "STEP, STL and other programs' "
                      "files, into this document", "Import..."))),
            Command("save", "Save", "Save", (
                Entry("save", "Save", "This document", "Save"),
                Entry("save", "Save All", "Every open document that has "
                      "changed", "Save All"))),
            Command("save_as", "Save As", "Save As...", (
                Entry("save_as", "Save As", "Under another name or in "
                      "another folder", "Save As..."),
                Entry("template", "Save as Template", "To start new "
                      "documents from", "Save as Template..."))),
            Command("export", "Export", "Export...", (
                Entry("export", "Export", "STEP, STL, 3MF and other "
                      "formats", "Export..."),
                Entry("export_pdf", "Datasheet", "What there is to know "
                      "about the part, on paper", "Datasheet..."),
                Entry("doc_drawing", "Drawing Package", "All the drawings "
                      "in one go", "Drawing Package..."),
                Entry("projects", "Pack and Go", "The document with every "
                      "file it uses", "Pack and Go..."),
                Entry("doc_part", "Save Copy As Part", "A whole assembly "
                      "as a single part", "Save Copy As Part..."))),
            None,
            Command("projects", "Manage", "", (
                Entry("projects", "Projects", "Where documents are kept",
                      "Projects..."),
                Entry("projects", "Design Assistant", "What uses what, and "
                      "renaming it safely", "Design Assistant..."),
                Entry("versions", "Versions", "This document as it was "
                      "before", "Versions..."),
                Entry("params", "Parameters", "The names and values that "
                      "drive the model", "Parameters..."),
                Entry("properties", "Document Settings", "Units and the "
                      "rest, for this document only",
                      "Document Settings..."),
                Entry("view_visible", "Quick Setup", "The mouse, the text "
                      "size and the look, tried out on a small part",
                      "Quick Setup..."))),
            Command("properties", "icProperties", "icProperties..."),
            None,
            Command("print", "Print", "Print..."),
            None,
            Command("doc_close", "Close", "Close", (
                Entry("doc_close", "Close", "This document", "Close"),
                Entry("doc_close", "Close All", "Every open document",
                      "Close All"),
                Entry("doc_close", "Close Others", "All but this one",
                      "Close Others"))),
            None,
            Command("help_round", "Help", "", (
                Entry("check_updates", "Check for Updates", "Whether there "
                      "is a newer version", "Check for Updates..."),
                Entry("check_updates", "Check at Start", "Look for a newer "
                      "version each time InventCraft starts",
                      "Check for Updates at Start"),
                Entry("help_round", "News", "Show or hide the news on the "
                      "home page", "Show News from InventCraft"),
                Entry("ai_chat", "AI Chat", "Ask about the model or have "
                      "it changed", "AI Chat..."),
                Entry("file", "About", "The version, and who made it",
                      "About %s..." % APP_NAME))),
        ]
        self.file_menu = menu
        menu.aboutToShow.connect(self._sync_file_menu)
        self.ribbon.set_file_menu(menu)

    # -- docks --------------------------------------------------------------

    def _build_docks(self) -> None:
        # one dock, two trees: the feature tree for a part, the component tree
        # for an assembly.  Swapping the page keeps the dock's size and
        # position, which is what the user expects when they open a file.
        self.browser = ModelBrowser(self)
        self.browser_stack = QtWidgets.QStackedWidget(self)
        self.browser_stack.addWidget(self.browser)
        self.assembly_panel = AssemblyBrowserPanel(
            self.assembly_ui.browser, self)
        self.assembly_ui.browser.document_for = self.component_document
        self.assembly_ui.browser.feature_activated.connect(self.edit_feature)
        # a part edited in place keeps its own tree's menu, Delete and F2
        # in the assembly's tree, where its features are shown (GitHub #39)
        self.assembly_ui.browser.part_menu = self._in_place_feature_menu
        self.assembly_ui.browser.part_delete = self.delete_feature
        self.assembly_ui.browser.part_rename = self._in_place_rename
        # its Origin and its End of Part too (GitHub #60, #53)
        self.assembly_ui.browser.part_plane_requested.connect(
            self._in_place_plane)
        self.assembly_ui.browser.part_rollback_requested.connect(
            lambda index: self._in_place_rollback(index))
        self.browser_stack.addWidget(self.assembly_panel)
        self.browser_stack.addWidget(self.cam_ui.browser)
        self.browser_stack.addWidget(self.drawing_ui.browser)

        dock = QtWidgets.QDockWidget("Model", self)
        dock.setObjectName("ModelDock")
        dock.setWidget(self.browser_stack)
        dock.setFeatures(QtWidgets.QDockWidget.DockWidgetMovable
                         | QtWidgets.QDockWidget.DockWidgetFloatable)
        self.addDockWidget(QtCore.Qt.LeftDockWidgetArea, dock)
        dock.setMinimumWidth(230)
        self.browser_dock = dock

        # icLogic sits above the tree, where iLogic sits in Inventor, and
        # starts hidden: most documents have no rules and a panel for
        # nothing is a panel in the way.
        self.rules_panel = RulesPanel(self)
        self.rules_panel.changed.connect(self._rules_changed)
        # what a rule calls when it asks for a window of its own
        core_rules.show_form = (
            lambda document, title, controls:
            open_form(self, document, title, controls))
        rules_dock = QtWidgets.QDockWidget("icLogic", self)
        rules_dock.setObjectName("RulesDock")
        rules_dock.setWidget(self.rules_panel)
        rules_dock.setFeatures(QtWidgets.QDockWidget.DockWidgetMovable
                               | QtWidgets.QDockWidget.DockWidgetFloatable
                               | QtWidgets.QDockWidget.DockWidgetClosable)
        self.addDockWidget(QtCore.Qt.LeftDockWidgetArea, rules_dock)
        self.splitDockWidget(rules_dock, dock, QtCore.Qt.Vertical)
        rules_dock.hide()
        rules_dock.visibilityChanged.connect(self._rules_dock_shown)
        self.rules_dock = rules_dock

        # The Properties panel used to sit under the tree taking a third
        # of it.  Material and appearance now live on the top strip where
        # they belong, and the numbers it showed - mass, volume, bounding
        # box - are a dialog, because they are something you go and look
        # at rather than something you watch.  It is still built, just not
        # docked, so everything that feeds it keeps working.
        self.properties = PropertiesPanel(self)
        self.properties.update_requested.connect(self.update_mass)
        # It is a child of the window but no longer in any layout, and Qt
        # draws a visible child with no layout at 0,0 - which put it over
        # the quick access icons as a strip of half-clipped text.  It
        # stays hidden until show_properties puts it in its own window.
        self.properties.hide()
        self.properties_dock = None

    def _build_material_bar(self) -> None:
        self._component_docs = {}
        # ghosts get their own ids, below anything a document can hand out
        self._ghost_id = 0
        self.material_bar = MaterialBar(self)
        self.ribbon.material_slot.addWidget(self.material_bar)
        self.material_bar.material_changed.connect(self.set_material)
        self.material_bar.appearance_changed.connect(self.set_appearance)
        self.material_bar.browse_requested.connect(self.browse_materials)
        self.material_bar.adjust_requested.connect(self.adjust_appearance)

    def _material_target(self):
        """What the material pickers are pointing at right now.

        In a part, the part.  In an assembly, whichever component is
        selected, because an assembly is not made of anything - its parts
        are, and each of them has its own material.  With nothing selected
        there is no sensible answer, so the pickers go grey rather than
        pretending to set something.
        """
        if not self.in_assembly:
            document = self.document
            return document if hasattr(document, "material") else None

        picked = self.assembly_ui.selected_occurrences()
        if not picked:
            return None
        return self._component_document(picked[0])

    def _component_document(self, occurrence_id: int):
        """The part document behind a component, opened for editing.

        One open in a tab, or in place, is that document: a second copy,
        saved, would leave the tab with the old material, and the tab's
        next save would put it back.  Otherwise loaded from disk rather
        than from the shape cache, because setting a material has to be
        saved back into the part's own file: that is where it belongs, and
        it is what makes every other assembly using the part agree about
        what it is made of.
        """
        self._component_docs.pop(occurrence_id, None)
        doc = self.assembly
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return None
        path = occurrence.ref.resolve(doc.base_dir) if doc.base_dir else None
        if path is None or not os.path.exists(path):
            return None
        live = self._live_document(path)
        # a copy left from an edit in place, all of it saved, is no more
        # than the file, and nothing would save it again: then the file
        if live is not None and (getattr(live, "modified", False)
                                 or self.session.by_path(path) is not None):
            return live
        try:
            from ..core.assembly import open_any

            loaded = open_any(path)
        except Exception:
            return None
        self._component_docs[occurrence_id] = (path, loaded)
        return loaded

    def _save_component_material(self, occurrence_id: int,
                                 rebuild: bool = True) -> None:
        """Write a component's material back into its own file."""
        held = self._component_docs.get(occurrence_id)
        if held is None:
            return
        path, document = held
        try:
            document.save(path)
        except Exception as exc:
            self.status_message.setStyleSheet("color: %s;" % C.error)
            self.status_message.setText("Could not save %s: %s"
                                        % (os.path.basename(path), exc))
            return
        self._let_go_in_place(path)         # which has the old one still
        if self.assembly is not None:
            self.assembly.library.forget(path)
            if rebuild:
                self.assembly_ui.rebuild()

    def _material_targets(self):
        """Every document the material pickers set: (component, document).

        In a part, the part.  In an assembly, every component picked, from
        the tree or with a box in the view, so several parts take one
        material in one go; two copies of one part are one document.
        """
        if not self.in_assembly:
            document = self._material_target()
            return [(None, document)] if document is not None else []
        out, seen = [], set()
        for oid in self.assembly_ui.selected_occurrences():
            document = self._component_document(oid)
            if document is None or id(document) in seen:
                continue
            seen.add(id(document))
            out.append((oid, document))
        return out

    def set_material(self, name: str) -> None:
        targets = [(oid, d) for oid, d in self._material_targets()
                   if d.material != name]
        if not name or not targets:
            return
        resized = []
        for _oid, document in targets:
            document.push_undo()
            was = getattr(document, "_screw_key", str)()
            document.material = name
            if getattr(document, "_screw_key", str)() != was:
                resized.append(document)
            # the density moves with it, so anything holding an override
            # from an older file has to let go or the mass will not follow
            document._density_override = None
            document.modified = True
        for document in resized:
            # a hole for a screw is printed bigger and machined to size
            if document is not self.document:
                document.rebuild()
        self._after_material_set(targets)
        self._material_changed()
        if resized:
            self.rebuild(keep_camera=True)
        document = targets[0][1]
        if len(targets) > 1:
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Material: %s, on %d parts" % (name, len(targets)))
            return
        self.status_message.setStyleSheet("")
        # The new mass, when it costs nothing: measured already, or a body
        # small enough to measure without anybody noticing. A large import
        # takes seconds to integrate, and a colour change is not the moment
        # to freeze for it; Properties shows it on request.
        mass = None
        try:
            known = getattr(document, "known_volume", lambda: None)()
            if known is not None:
                mass = known / 1000.0 * document.density
            elif document.shape is not None and \
                    len(kernel.faces(document.shape)) <= 2000:
                mass = document.mass_properties().get("mass_g")
        except Exception:
            pass
        self.status_message.setText(
            "Material: %s%s" % (name, ("  -  %.1f g" % mass)
                                if mass else ""))

    def _picked_bodies(self):
        """The solids picked in a part's tree, by name: what an appearance
        goes on when there are any (GitHub #65)."""
        if self.in_assembly or not self.in_part:
            return []
        from .browser import ROLE_ID as _ID, ROLE_KIND as _KIND
        names = []
        for item in self.browser.selectedItems():
            if item.data(0, _KIND) == "body":
                names.append(str(item.data(0, _ID)))
        known = {b.name for b in getattr(self.document, "bodies", [])}
        return [n for n in names if n in known]

    def _colour_faces(self, faces, name):
        if self.document.set_face_appearance(faces, name):
            self._material_changed()
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                i18n.tr("Face appearance: %s") % (name or i18n.tr("From body")))

    def set_appearance(self, name: str) -> None:
        if self.in_part and not self.editor.active:
            faces = self.viewport.selected_faces()
            if faces:
                self._colour_faces(faces, name)
                return
        bodies = self._picked_bodies()
        if bodies:
            # Inventor's way: with solids picked, their look changes and the
            # rest of the part keeps its own
            document = self.document
            document.push_undo()
            for body in bodies:
                if name:
                    document.body_appearances[body] = name
                else:
                    document.body_appearances.pop(body, None)
                document.body_colours.pop(body, None)
            document.modified = True
            self._material_changed()
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Appearance: %s, on %s" % (name or "from the part",
                                          ", ".join(
                                              document.solid_label(b)
                                              if hasattr(document,
                                                         "solid_label")
                                              else b for b in bodies)))
            return
        targets = [(oid, d) for oid, d in self._material_targets()
                   if getattr(d, "appearance", "") != name]
        if not targets:
            return
        for _oid, document in targets:
            document.push_undo()
            document.appearance = name
            document.modified = True
        self._after_material_set(targets)
        self._material_changed()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Appearance: %s%s" % (name or "from the material",
                                  ", on %d parts" % len(targets)
                                  if len(targets) > 1 else ""))

    def _after_material_set(self, targets=None) -> None:
        """If the pickers were aimed at components, save them back."""
        if not self.in_assembly:
            return
        if targets is None:
            picked = self.assembly_ui.selected_occurrences()
            targets = [(picked[0], None)] if picked else []
        for _oid, document in targets:
            # open in a tab: changed there, and saved with the rest of the
            # work in it.  This assembly has it already, so it is behind on
            # nothing it was not behind on before
            entry = self.session.by_document(document) \
                if document is not None else None
            if entry is not None:
                level = entry.published == entry.revision
                if entry.note_change() and level:
                    entry.publish()
                    here = self.session.active
                    if here is not None:
                        here.sources[os.path.normcase(entry.path)] = \
                            entry.published
            elif document is not None and self.assembly is not None \
                    and any(held is document
                            for held in self._in_place_docs.values()):
                # still to be saved from an edit in place: it goes with
                # the assembly, which has to ask before it is closed
                self.assembly.modified = True
        saving = [oid for oid, _document in targets
                  if oid in self._component_docs]
        for i, oid in enumerate(saving):
            # the assembly is rebuilt once, after the last of them
            self._save_component_material(oid, rebuild=i == len(saving) - 1)

    def _material_changed(self) -> None:
        """Redraw with the new look, and refresh everything that shows it."""
        if self.in_assembly:
            self.assembly_ui.rebuild()
        elif self.document is not None:
            self._show_again(self.document)
        self.properties.update_from(self._material_target())
        self.material_bar.set_document(self._material_target())
        self.refresh_tabs()     # the star of a part with a tab of its own
        self.update_title()

    def browse_materials(self, appearance: bool = False, faces=()) -> None:
        document = self._material_target()
        current = ""
        if document is not None:
            current = (getattr(document, "appearance", "") if appearance
                       else document.material)
        dialog = MaterialBrowser(self, appearance, current)
        dialog.chosen.connect(
            lambda name, is_appearance:
            self._colour_faces(faces, name) if is_appearance and faces
            else self.set_appearance(name) if is_appearance
            else self.set_material(name))
        dialog.exec()
        if dialog.edited and document is not None:
            self._material_changed()        # seen on what is open too
        self.material_bar.set_document(self._material_target())

    def adjust_appearance(self) -> None:
        """Adjust: the appearance in use, changed while it is looked at.
        The window stays beside the model, which can be turned meanwhile;
        Cancel puts everything back."""
        from ..core import materials as _materials
        from .materials_ui import MaterialEditor
        held = getattr(self, "_adjusting", None)
        if held is not None:
            held.raise_()
            return
        document = self._material_target()
        if document is None:
            return
        bodies = self._picked_bodies()
        look = (document.appearance_of(bodies[0]) if bodies else None) \
            or document.material_appearance
        dialog = MaterialEditor(self, look, True)
        dialog.setWindowTitle("Adjust: " + look.name)
        dialog.setModal(False)
        dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self._adjusting = dialog
        dialog.previewed.connect(
            lambda now: self.viewport.preview_appearance(look.name, now))

        def finish(result: int) -> None:
            self._adjusting = None
            dialog._settling.stop()
            if result == QtWidgets.QDialog.Accepted:
                now = dialog.result_item()
                library = _materials.library()
                if now.to_dict() != look.to_dict():
                    library.put_appearance(now)
                    if library.path:
                        library.save_user()
                    if now.name != look.name:
                        # called something else: a new one, put on what
                        # this was adjusted for
                        self.set_appearance(now.name)
                    if self.document is not None:
                        self.document.modified = True
            self._material_changed()

        dialog.finished.connect(finish)
        dialog.show()

    # -- status bar ---------------------------------------------------------

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        self.status_message = StatusLabel("Ready")
        i18n.translated_label(self.status_message)
        bar.addWidget(self.status_message, 0)
        self._watch_system_theme()

        self._build_sketch_toggles(bar)

        # the degrees of freedom left in the sketch, as a badge coloured
        # as the geometry is: too easy to miss as plain text (GitHub #11)
        self.status_sketch = QtWidgets.QLabel("")
        self.status_sketch.setObjectName("sketchFreedom")
        self.status_sketch.setToolTip(
            "How much of the sketch is still free to move.\n"
            "Geometry still free is drawn in this colour; add dimensions\n"
            "or constraints until it reads Fully constrained.")
        bar.addPermanentWidget(self.status_sketch)
        # a conflict's one-click way out, shown only while there is one
        self.status_fix = QtWidgets.QToolButton()
        self.status_fix.setObjectName("sketchFix")
        self.status_fix.setText("Fix")
        self.status_fix.setAutoRaise(True)
        self.status_fix.clicked.connect(self.fix_sketch_conflict)
        self.status_fix.hide()
        bar.addPermanentWidget(self.status_fix)

        self.status_update = QtWidgets.QLabel("")
        self.status_update.setStyleSheet("color: %s; padding-right: 12px;"
                                         % C.warn)
        self.status_update.setToolTip(
            "A part this document places has been edited in its own tab. "
            "Press Local Update to take the change.")
        bar.addPermanentWidget(self.status_update)

        # the frame time readout, shown only while View > Frame Time is on
        self.status_frame = QtWidgets.QLabel("")
        self.status_frame.setProperty("hint", True)
        self.status_frame.setVisible(False)
        bar.addPermanentWidget(self.status_frame)
        self.status_build = QtWidgets.QLabel("")
        self.status_build.setStyleSheet("padding-right: 12px;")
        bar.addPermanentWidget(self.status_build)

        # the document's units, and the way to change them: click it
        from ..core import units as unitlib
        self.status_units = QtWidgets.QToolButton()
        self.status_units.setText("mm")
        self.status_units.setAutoRaise(True)
        self.status_units.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        # a line before each of the two, as between Inventor's
        apart = ("color: %s; border: none; border-left: 1px solid %s;"
                 " padding: 1px 12px 1px 8px;" % (C.text_dim, C.border_light))
        self.status_units.setStyleSheet(apart)
        menu = QtWidgets.QMenu(self.status_units)
        self._unit_actions = {}
        group = QtGui.QActionGroup(menu)
        for key, label in unitlib.LABELS.items():
            action = menu.addAction("%s  (%s)" % (label, key))
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(
                lambda _=False, k=key: self.change_units(k))
            self._unit_actions[key] = action
        self.status_units.setMenu(menu)
        # which trade's tools the ribbon shows, where AutoCAD keeps its
        # workspaces
        self.status_trade = QtWidgets.QToolButton()
        self.status_trade.setAutoRaise(True)
        self.status_trade.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.status_trade.setStyleSheet(apart)
        self.status_trade.setToolTip(
            "Workspace: which tabs and panels the ribbon shows")
        trades = QtWidgets.QMenu(self.status_trade)
        trades.aboutToShow.connect(lambda: self._fill_trades(trades))
        self.status_trade.setMenu(trades)
        self.ribbon.menu_requested.connect(self._ribbon_menu)
        self._show_trade()
        # what is selected, measured, with no command started (#49)
        from .inspect6_ui import LiveReadout
        self.live_readout = LiveReadout(self)
        bar.addPermanentWidget(self.live_readout)
        bar.addPermanentWidget(self.status_trade)
        bar.addPermanentWidget(self.status_units)

    def set_document_units(self, unit: str) -> None:
        """Change what the active document's lengths are shown in.

        Geometry is millimetres inside and stays exactly where it is; what
        changes is how every length reads and what a number typed without
        a unit means from now on.  Expressions already typed keep their
        meaning, because they were stored with their units.
        """
        from ..core import units as unitlib

        document = self.active_document
        unit = unitlib.known(unit)
        if document is None or getattr(document, "units", "mm") == unit:
            self._sync_units()
            return
        if hasattr(document, "push_undo"):
            document.push_undo()
        document.units = unit
        document.modified = True
        self._sync_units()
        self._update_title()
        self.editor.units_changed()
        if self.in_part:
            # the dimensions on visible sketches read in the new unit too
            self._draw_visible_sketches()
        self.properties.update_from(document)
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Units: %s. Nothing in the model moved; lengths read in %s now."
            % (unitlib.LABELS[unit], unit))

    def change_units(self, unit: str) -> None:
        """Change the active document's unit, from icProperties or the
        status bar, asking how first when it is a part.

        A part can be converted, which keeps its size, or keep its
        numbers, which rescales it: the second is for a part drawn in the
        wrong unit, or a file that came in without one.  An assembly only
        has the first; its size is its parts'.  A drawing is written in
        millimetres or in inches, and asks nothing.
        """
        from ..core import units as unitlib

        if self.in_drawing:
            # on a sheet the active document is an empty part behind it
            self.drawing_ui.write_in(unit)
            self._sync_units()
            return
        document = self.active_document
        unit = unitlib.known(unit)
        old = unitlib.known(getattr(document, "units", "mm") or "mm")
        if document is None or unit == old:
            self._sync_units()
            return
        how = "convert"
        if hasattr(document, "features"):
            how = self._ask_unit_change(document, old, unit)
        if how == "keep":
            self.keep_numbers(unit)
        elif how == "convert":
            self.set_document_units(unit)
        else:
            self._sync_units()

    def _ask_unit_change(self, document, old: str, new: str) -> Optional[str]:
        """Convert, keep the numbers, or neither: "convert", "keep", None."""
        from ..core import units as unitlib

        sample = unitlib.to_mm(1.0, new)
        box = QtWidgets.QMessageBox(self)
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setWindowTitle("Units")
        box.setText("Change %s from %s to %s?" % (
            self._document_label(document), unitlib.LABELS[old].lower(),
            unitlib.LABELS[new].lower()))
        words = unitlib.LABELS[new].lower()
        box.setInformativeText(
            "Convert: the part keeps its size, and every number is "
            "shown in %s. %s %s reads 1 %s.\n\n"
            "Keep the numbers: every number stays as it is, now in %s, so "
            "the part is rescaled %s times. For a part drawn in the wrong "
            "unit, or a file that came in without one."
            % (words, unitlib.fmt(unitlib.to_unit(sample, old), 6), old, new,
               words, unitlib.fmt(unitlib.factor(new) / unitlib.factor(old),
                                  6)))
        convert = box.addButton("Convert", QtWidgets.QMessageBox.AcceptRole)
        keep = box.addButton("Keep the numbers",
                             QtWidgets.QMessageBox.ActionRole)
        box.addButton(QtWidgets.QMessageBox.Cancel)
        # the theme's buttons are sized for one word; this one has three
        keep.setMinimumWidth(
            keep.fontMetrics().horizontalAdvance(keep.text()) + 36)
        box.setDefaultButton(convert)
        box.exec()
        clicked = box.clickedButton()
        if clicked is convert:
            return "convert"
        if clicked is keep:
            return "keep"
        return None

    def _document_label(self, document) -> str:
        path = getattr(document, "path", "") or ""
        if path:
            return os.path.splitext(os.path.basename(path))[0]
        return "this part"

    def keep_numbers(self, unit: str) -> None:
        """Change the active part's unit and keep its numbers: it rescales."""
        from ..core import rescale
        from ..core import units as unitlib

        document = self.active_document
        if document is None or not hasattr(document, "features"):
            return
        old = unitlib.known(getattr(document, "units", "mm") or "mm")
        if self.editor.active:
            # the sketch being edited is rescaled with the rest, and is
            # easier to come back into than to carry through it
            self.finish_sketch()
        document.push_undo()
        notes = rescale.keep_numbers(document, unit)
        self._sync_units()
        self._update_title()
        self.rebuild(keep_camera=True)
        if self.document is document:
            self.viewport.fit_all()
        self.status_message.setStyleSheet("")
        text = ("Units: %s. The numbers stayed, so the part is %s times "
                "the size it was." % (
                    unitlib.LABELS[unitlib.known(unit)],
                    unitlib.fmt(unitlib.factor(unitlib.known(unit))
                                / unitlib.factor(old), 6)))
        if notes:
            text += " Not rescaled: %s." % "; ".join(notes)
        self.status_message.setText(text)

    def _sync_units(self) -> None:
        from ..core.drawunits import UNITS
        from .panels import DRAWING_UNITS

        document = self.active_document
        unit = getattr(document, "units", "mm") or "mm"
        if self.in_drawing:
            document = self.drawing
            unit = document.size_unit
        for key, action in self._unit_actions.items():
            action.setEnabled(not self.in_drawing or key in UNITS)
        self.status_units.setToolTip(
            DRAWING_UNITS if self.in_drawing else
            "Units of this document. Changing them changes how lengths are "
            "shown and what a bare number means; nothing in the model moves.")
        self.status_units.setText(unit)
        action = self._unit_actions.get(unit)
        if action is not None:
            action.setChecked(True)
        properties = getattr(self, "doc_properties", None)
        if properties is not None and properties.document is document:
            properties.show_units(unit)

    # -- shortcuts ----------------------------------------------------------

    def _build_shortcuts(self) -> None:
        """Every command with a key, from the one table in ui.shortcuts.

        The keys come from there and from Preferences, where somebody may
        have set their own; apply_shortcuts puts new ones on at once.
        Return is deliberately NOT among them: it belongs to whatever is
        being typed into, and an app-wide one swallowed it before the
        sketcher's heads-up fields ever saw it.
        """
        slots: Dict[str, Callable] = {
            "new": self.new_any,
            "open": self.open_document,
            "save": self.save_document,
            "save_as": lambda: self.save_document(as_new=True),
            "close": lambda: self.close_entry(self.session.active),
            "undo": self.undo,
            "redo": self.redo,
            "redo_alt": self.redo,
            "parameters": self.edit_parameters,
            "local_update": self.local_update,
            "visibility": lambda: self._on_picked_components("visible"),
            "transparency": lambda: self._on_picked_components(
                "transparent"),
            "next_document": lambda: self.cycle_documents(1),
            "previous_document": lambda: self.cycle_documents(-1),
            "copy": self._copy_shortcut,
            "paste": self._paste_shortcut,
            "measure": self.open_measure,
            "sketch": self.start_sketch,
            "extrude": lambda: self.new_feature(ExtrudeFeature),
            "revolve": lambda: self.new_feature(RevolveFeature),
            "hole": lambda: self.new_feature(HoleFeature),
            "fillet": lambda: self.new_feature(FilletFeature),
            "press_pull": self.press_pull,
            "line": lambda: self._last_tool(self.line_button),
            # the same keys mean the assembly commands while an assembly is
            # open, which is how Inventor's contextual shortcuts read
            "circle": lambda: (self.assembly_ui.constrain(MATE)
                               if self.in_assembly
                               else self._last_tool(self.circle_button)),
            "arc": lambda: self._last_tool(self.arc_button),
            "rectangle": lambda: self._last_tool(self.rect_button),
            "dimension": lambda: self.set_sketch_tool("dimension"),
            "slice_graphics": self._swap_slice,
            "show_constraints": lambda: self._show_constraints(True),
            "hide_constraints": lambda: self._show_constraints(False),
            "place": self._place_shortcut,
            "joint": lambda: (self.assembly_ui.joint() if self.in_assembly
                              else None),
            "free_move": self._move_shortcut,
            "free_rotate": lambda: (self.toggle_component_tool("rotate")
                                    if self.in_assembly else None),
            "cam_sheet": lambda: (self.cam_ui.sheet_dialog() if self.in_cam
                                  else None),
            "find_command": self.find_command,
        }
        self._shortcut_actions: Dict[str, QtGui.QAction] = {}
        for command, slot in slots.items():
            action = QtGui.QAction(self)
            action.setShortcutContext(QtCore.Qt.ApplicationShortcut)
            action.triggered.connect(slot)
            self.addAction(action)
            self._shortcut_actions[command] = action
        self.apply_shortcuts()

    def apply_shortcuts(self) -> None:
        """Put the keys on: the defaults, and anybody's own over them."""
        from . import shortcuts

        keys = shortcuts.effective()
        for command, action in self._shortcut_actions.items():
            action.setShortcut(QtGui.QKeySequence(keys.get(command, "")))

    def _copy_shortcut(self) -> None:
        if self.in_assembly:
            if self.assembly_ui.selected_occurrences():
                self.assembly_ui.copy_selected()
            else:
                self.copy_document()
        elif self.in_part and not self.editor.active and not self.in_place:
            self.copy_document()

    def copy_document(self) -> None:
        """The part or assembly open now on the clipboard, to paste into
        an assembly as a component (Ctrl+C at the top of its tree)."""
        from .assembly_ui import put_on_clipboard

        doc = self.assembly if self.in_assembly else self.document
        path = getattr(doc, "path", "") or ""
        if not path or not os.path.exists(path):
            self.status_message.setStyleSheet("color: %s;" % C.warn)
            self.status_message.setText(
                "Save it first: what is pasted into an assembly is its file.")
            return
        put_on_clipboard([{"path": os.path.abspath(path)}])
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Copied %s. Ctrl+V in an assembly places it."
            % os.path.basename(path))

    def _paste_shortcut(self) -> None:
        if self.in_assembly:
            self.assembly_ui.paste()

    def _place_shortcut(self) -> None:
        if self.in_cam:
            self.cam_ui.add_part()
        elif self.in_assembly:
            self.assembly_ui.place_component()

    def _move_shortcut(self) -> None:
        if self.in_cam:
            self.toggle_cam_tool("move")
        elif self.in_assembly:
            self.toggle_component_tool("move")

    # -- signal wiring ------------------------------------------------------

    def _connect(self) -> None:
        b = self.browser
        b.feature_activated.connect(self.edit_feature)
        b.feature_selected.connect(self._browser_selected)
        b.plane_activated.connect(self.start_sketch_on_plane)
        b.delete_requested.connect(self.delete_feature)
        b.rename_requested.connect(self.rename_feature)
        b.solid_rename_requested.connect(self.rename_solid)
        b.flat_requested.connect(self._flat_requested)
        b.suppress_toggled.connect(self.toggle_suppress)
        b.suppress_rule_requested.connect(self.edit_suppress_rule)
        b.why_requested.connect(self.edit_why)
        b.relationships_requested.connect(self.show_relationships)
        b.recognize_threads_requested.connect(self.recognize_threads)
        b.derive_requested.connect(self.derive_action)
        b.share_toggled.connect(self.toggle_share)
        b.plane_visibility_toggled.connect(self.toggle_plane_visibility)
        b.planes_visibility_requested.connect(self.set_planes_visibility)
        b.item_clicked.connect(self._tree_item_clicked)
        b.body_visibility_requested.connect(self.set_body_visibility)
        b.picked_changed.connect(self._tree_picked)
        b.hovered_changed.connect(self._tree_hovered)
        self.viewport.hover_changed.connect(self._view_hovered)
        b.sketch_on_plane_requested.connect(self.start_sketch_on_plane)
        b.plane_action_requested.connect(self.plane_action)
        b.annotation_requested.connect(self.model_annotate.action)
        b.move_requested.connect(self.move_feature)
        b.reorder_requested.connect(self.reorder_feature)
        b.rollback_requested.connect(self.set_rollback)
        b.delete_below_requested.connect(self.delete_features_below)
        b.model_state_requested.connect(self.model_state_action)
        b.visibility_toggled.connect(lambda _fid: (
            self._draw_visible_sketches(), self._update_title()))
        b.properties_requested.connect(self.show_properties)
        b.copy_requested.connect(self.copy_document)
        b.open_location_requested.connect(
            lambda: self.open_file_location(self.document.path))
        b.create_drawing_requested.connect(self.create_drawing)
        b.open_drawing_requested.connect(self.open_paired_drawing)
        b.move_file_requested.connect(self.move_file)

        self.viewport.selection_changed.connect(self._on_viewport_selection)
        self.viewport.selection_changed.connect(
            lambda: self.live_readout.update_from_view())
        self.viewport.selection_changed.connect(
            lambda: self.viewport.recut_for_selection())
        self.viewport.section_drag_pressed.connect(self._section_drag_pressed)
        self.viewport.axis_drag_moved.connect(self._section_drag_moved)
        self.viewport.axis_drag_finished.connect(self._section_drag_finished)
        self.viewport.escape_pressed.connect(self._on_escape)
        self.viewport.enter_pressed.connect(self._viewport_enter)
        self.viewport.context_menu_requested.connect(self._viewport_menu)
        self.viewport.view_setup_of = self._view_setup
        self.viewport.before_navigation.connect(self._remember_view)
        self.viewport.view_command.connect(self.navigate_view)
        self.viewport.home_clicked.connect(lambda: self.navigate_view("home"))
        self.viewport.cube_menu_requested.connect(self._cube_menu)
        self.viewport.orbit_menu_requested.connect(
            lambda at: self.build_orbit_menu(QtWidgets.QMenu(self)).exec(at))
        self.viewport.component_activated.connect(self._component_activated)
        self.viewport.delete_pressed.connect(self._viewport_delete)
        self.viewport.plane_tool_pressed.connect(self._plane_tool_pressed)
        self.viewport.model_edge_picked.connect(self._project_picked_edge)
        self.viewport.hover_probe = self._hover_neighbour_edge
        self._hovered_edge = None
        self.viewport.plane_picker_dismissed.connect(self._draw_visible_planes)
        self.viewport.axis_drag_moved.connect(self._plane_drag_moved)
        self.viewport.axis_drag_finished.connect(self._plane_drag_finished)

        self.editor.changed.connect(self._on_sketch_changed)
        self.editor.status_changed.connect(self._show_sketch_status)
        self.editor.hint_changed.connect(self.ribbon.set_hint)
        self.editor.constraint_armed.connect(
            lambda _kind: self._sync_tool_buttons())
        self.editor.tool_finished.connect(self._sync_tool_buttons)
        self.editor.tool_changed.connect(
            lambda _tool: self._sync_tool_buttons())


    def _on_viewport_ready(self) -> None:
        # Opening the first document is what brings the viewer up, and the
        # open goes on to rebuild and draw it anyway. Doing it here as well
        # drew a whole assembly twice.
        if not self._activating:
            self.rebuild(keep_camera=False)
        self._start_spacemouse()

    # ---------------------------------------------------------- SpaceMouse

    def _start_spacemouse(self) -> None:
        self.spacemouse.moved.connect(self._spacemouse_moved)
        self.spacemouse.connected.connect(self._spacemouse_connected)
        self.spacemouse.disconnected.connect(self._spacemouse_disconnected)
        if not self.spacemouse.start():
            self.spacemouse_btn.setEnabled(False)
            self.spacemouse_btn.setToolTip(
                "Install hidapi, or comtypes with 3DxWare, to use a "
                "3Dconnexion device")

    def _spacemouse_moved(self, tx, ty, tz, rx, ry, rz) -> None:
        # Sketching used to lock the view to the plane.  That is the right
        # default for the mouse, which is drawing, but the SpaceMouse is the
        # other hand: tipping the model a few degrees to see what you are
        # drawing against is exactly what it is for.
        s = self.spacemouse.settings
        view = getattr(self, "practice_view", None) or self.viewport
        view.apply_spacemouse(tx, ty, tz, rx, ry, rz,
                              s.pan_speed, s.zoom_speed, s.rotate_speed)

    def _spacemouse_connected(self, name: str) -> None:
        self.spacemouse_btn.setChecked(True)
        self.spacemouse_btn.setToolTip("%s - click for settings" % name)
        # found in the background now, a moment after start: it must not
        # write over what the status bar is telling about real work
        if not self.status_message.text().strip():
            self.status_message.setStyleSheet("")
            self.status_message.setText("%s connected." % name)

    def _spacemouse_disconnected(self) -> None:
        self.spacemouse_btn.setChecked(False)
        self.spacemouse_btn.setToolTip("No 3Dconnexion device found")

    def _spacemouse_clicked(self) -> None:
        if self.spacemouse_dialog is None:
            self.spacemouse_dialog = SpaceMouseDialog(self.spacemouse, self)
        self.spacemouse_dialog.show()
        self.spacemouse_dialog.raise_()
        self.spacemouse_btn.setChecked(self.spacemouse.is_connected
                                       and self.spacemouse.settings.enabled)

    # ============================================================== document

    # ------------------------------------------------------- the start page

    def show_start_page(self) -> None:
        self.start_page.refresh()
        self.stack.setCurrentWidget(self.start_page)
        # the icLogic panel is about a document, and Home has none: left
        # open, it went on listing the rules of a file already closed
        self.rules_panel.set_document(None)
        self.rules_dock.hide()
        self._rules_opened_itself = False
        self.ribbon.setEnabled(True)
        self.ribbon.set_pages_enabled(False)
        self.browser_dock.setVisible(False)
        self.doc_tabs.select(doctabs.HOME)
        self.status_message.setText(
            "Start a new part, or open one you saved earlier."
            if not len(self.session)
            else "%d document(s) open - pick one from the tabs below."
                 % len(self.session))

    def show_model(self) -> None:
        self.ribbon.set_pages_enabled(True)
        # a drawing lives on the sheet canvas; everything else on the viewport
        if self.in_drawing:
            self.stack.setCurrentWidget(self.sheet_canvas)
        else:
            self.stack.setCurrentWidget(self.viewport)
            self.viewport.sync_size()
        self.ribbon.setEnabled(True)
        self.browser_dock.setVisible(True)

    @property
    def on_start_page(self) -> bool:
        return self.stack.currentWidget() is self.start_page

    @property
    def in_assembly(self) -> bool:
        return self.assembly is not None

    @property
    def in_cam(self) -> bool:
        return self.cam is not None

    @property
    def in_drawing(self) -> bool:
        return self.drawing is not None

    @property
    def in_part(self) -> bool:
        """True when the modelling commands actually apply."""
        return (self.assembly is None and self.cam is None
                and self.drawing is None)

    @property
    def active_document(self):
        """Whichever document the window is actually editing."""
        if self.cam is not None:
            return self.cam
        if self.assembly is not None:
            return self.assembly
        return self.document

    # -- finding a command by name -----------------------------------------

    def _commands(self):
        """The ribbon's commands, gathered once: the ribbon does not
        change after it is built."""
        from .command_search import ribbon_commands
        if self._command_list is None:
            self._command_list = ribbon_commands(self.ribbon)
        return self._command_list

    # -- the ribbon by trade ------------------------------------------------

    def set_trade(self, name: str) -> None:
        """Show another workspace's tabs and panels."""
        from ..core import prefs as user_prefs
        mine = user_prefs.prefs()
        mine.workspace = name
        self._keep_prefs(mine)
        self._show_trade()
        self.start_page.refresh()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "%s: Search commands still finds everything." % name)

    def set_level(self, level: str) -> None:
        """Simple, Advanced or Expert: how much of it shows."""
        from ..core import levels, prefs as user_prefs
        mine = user_prefs.prefs()
        mine.level = levels.read(level)
        self._keep_prefs(mine)
        self._show_trade()
        self.start_page.refresh()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "%s: Search commands still finds everything." % mine.level)

    def _fill_levels(self, menu) -> None:
        """How much shows, under the workspaces in every menu of them."""
        from ..core import levels, prefs as user_prefs
        now = user_prefs.prefs().level
        menu.addSeparator()
        group = QtGui.QActionGroup(menu)
        for name, tip in levels.LEVELS.items():
            act = menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(name == now)
            act.setToolTip(tip)
            group.addAction(act)
            act.triggered.connect(lambda _c=False, n=name: self.set_level(n))

    @staticmethod
    def _keep_prefs(mine) -> None:
        try:
            mine.save()
        except OSError:
            pass                # a folder nobody may write: for this session

    def _show_trade(self) -> None:
        from ..core import prefs as user_prefs, workspaces
        mine = user_prefs.prefs()
        own = mine.workspaces_own
        from . import workspace_ui
        workspace_ui.fill_user_panels(self)
        from . import plugins_ui
        plugins_ui.places_changed(self)
        self.ribbon.withhold(lambda place: workspaces.shows(
            mine.workspace, place, mine.workspace_changes, own, mine.level))
        from ..core import levels
        now = workspaces.current(mine.workspace, own)
        self.status_trade.setText(now if mine.level == levels.EXPERT
                                  else "%s, %s" % (now, mine.level))
        workspace_ui.show_current(self)
        held = getattr(self, "_customize", None)
        if held is not None and held.isVisible() and not held._filling:
            held.fill()

    def _fill_trades(self, menu) -> None:
        from ..core import prefs as user_prefs, workspaces
        own = user_prefs.prefs().workspaces_own
        now = workspaces.current(user_prefs.prefs().workspace, own)
        menu.clear()
        for name in workspaces.names(own):
            act = menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(name == now)
            act.setIcon(icons.icon(workspaces.icon(name, own), 18))
            act.setToolTip(workspaces.describe(name, own))
            act.triggered.connect(lambda _c=False, n=name: self.set_trade(n))
        self._fill_levels(menu)
        from . import workspace_ui
        menu.addSeparator()
        menu.addAction("New Workspace...").triggered.connect(
            lambda: workspace_ui.new_workspace(self))
        menu.addAction("Customize...").triggered.connect(
            lambda: workspace_ui.customize(self))
        menu.setToolTipsVisible(True)

    def show_place(self, place: str, on: bool) -> None:
        """Show or hide a tab, or a panel in one, in this workspace."""
        from ..core import prefs as user_prefs, workspaces
        mine = user_prefs.prefs()
        workspaces.change(mine.workspace_changes, mine.workspace, place, on,
                          mine.workspaces_own, mine.level)
        self._keep_prefs(mine)
        self._show_trade()

    def _ribbon_menu(self, at) -> None:
        menu = self.ribbon_menu()
        menu.exec(at)
        menu.deleteLater()

    def ribbon_menu(self) -> QtWidgets.QMenu:
        """Inventor's menu on the ribbon: Show Panels, Show Tabs, and the
        workspaces."""
        from ..core import prefs as user_prefs, workspaces
        mine = user_prefs.prefs()
        ribbon = self.ribbon
        menu = QtWidgets.QMenu(self)

        def tick(sub, text, place):
            act = sub.addAction(text)
            act.setCheckable(True)
            act.setChecked(workspaces.shows(
                mine.workspace, place, mine.workspace_changes,
                mine.workspaces_own, mine.level))
            act.setEnabled(not workspaces.kept(place))
            act.triggered.connect(
                lambda on, p=place: self.show_place(p, on))
        panels = menu.addMenu("Show Panels")
        key = ribbon.current_tab()
        tab = ribbon.tab(key)
        for panel in (tab.panels if tab is not None else ()):
            if panel._wanted:
                tick(panels, panel.title, "%s/%s" % (key, panel.title))
        tabs = menu.addMenu("Show Tabs")
        for title, button in ribbon._buttons.items():
            if ribbon.tab_wanted(title):
                tick(tabs, button.text(), title)
        trades = menu.addMenu("Workspace")
        self._fill_trades(trades)
        reset = menu.addAction("Reset Ribbon")
        reset.setToolTip("This workspace's tabs and panels as they come, "
                         "without User Commands")
        now = workspaces.current(mine.workspace, mine.workspaces_own)
        reset.setEnabled(now in mine.workspace_changes
                         or now in mine.workspace_commands)
        reset.triggered.connect(self.reset_trade)
        from . import workspace_ui
        menu.addAction("Customize...").triggered.connect(
            lambda: workspace_ui.customize(self))
        return menu

    def reset_trade(self) -> None:
        from ..core import prefs as user_prefs, workspaces
        mine = user_prefs.prefs()
        now = workspaces.current(mine.workspace, mine.workspaces_own)
        mine.workspace_changes.pop(now, None)
        mine.workspace_commands.pop(now, None)
        self._keep_prefs(mine)
        self._show_trade()

    def _command_usable(self, command) -> str:
        """Why a command found cannot run here, or "" when it can."""
        tab_button = self.ribbon._buttons.get(command.tab)
        if tab_button is not None and not self.ribbon.tab_wanted(
                command.tab):
            if command.tab == TAB_SKETCH:
                return "in a sketch"
            if command.tab in (TAB_SHEET, TAB_FLAT):
                return "in a sheet metal part"
            homes = ((PART_TABS, "in a part"), (ASSEMBLY_TABS,
                                                 "in an assembly"),
                     (DRAWING_TABS, "in a drawing"), (CAM_TABS,
                                                       "in a CAM sheet"))
            for tabs, where in homes:
                if command.tab in tabs:
                    return where
            return "not here"
        if not command.button.isEnabled():
            return "not now"
        return ""

    def _sync_plugin_tabs(self) -> None:
        """The tabs plugins made of their own: shown with parts and
        assemblies, as the Plugins tab is."""
        kind = getattr(self, "_plugin_doc_type", None)
        show = kind in (fileformat.PART, fileformat.ASSEMBLY) and not \
            getattr(self, "on_start_page", False)
        for key in getattr(self, "_plugin_tabs", []):
            self.ribbon.set_tab_visible(key, show)

    def find_command(self) -> None:
        """Ctrl+F: the cursor in the search box."""
        self.command_search.begin()

    def _search_pinned(self, on: bool) -> None:
        prefs.prefs().search_open = on
        prefs.prefs().save()

    def quick_menu(self) -> QtWidgets.QMenu:
        """What the title row has, each ticked on or off, and what the
        material pickers used to have beside them."""
        menu = QtWidgets.QMenu(self)
        for key, name, on in self.ribbon.quick_buttons():
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(on)
            action.toggled.connect(
                lambda show, k=key: self._quick_shown(k, show))
        menu.addSeparator()
        self.material_bar.add_actions(menu)
        return menu

    def _quick_menu(self) -> None:
        menu = self.quick_menu()
        menu.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        button = self.ribbon.quick_menu_button
        menu.exec(button.mapToGlobal(QtCore.QPoint(0, button.height())))

    def _quick_shown(self, key: str, show: bool) -> None:
        mine = prefs.prefs()
        mine.quick_off = [k for k in mine.quick_off if k != key] + (
            [] if show else [key])
        self.ribbon.set_quick_off(mine.quick_off)
        mine.save()

    def _set_workspace(self, doc_type: str) -> None:
        """Point the ribbon, the browser and the viewport at one document kind."""
        self.studio.leave()
        for study in self.simulations:
            study.leave()
        self.ribbon.set_tab_visible(TAB_STUDIO, False)
        self.ribbon.set_tab_visible(TAB_SIMULATION, False)
        self.ribbon.set_tab_visible(TAB_AIRFLOW, False)
        self.ribbon.set_tab_visible(TAB_MOTION, False)
        wanted = {fileformat.ASSEMBLY: ASSEMBLY_TABS,
                  fileformat.CAM: CAM_TABS,
                  fileformat.DRAWING: DRAWING_TABS}.get(doc_type, PART_TABS)
        for title in ALL_TABS:
            self.ribbon.set_tab_visible(title, title in wanted)
        self._plugin_doc_type = doc_type
        self._sync_plugin_tabs()
        self.ribbon.set_tab_visible(TAB_SKETCH, False)
        sheet = doc_type == fileformat.PART and self._is_sheet_metal()
        self.flat_mode = False
        self.ribbon.set_tab_visible(TAB_FLAT, False)
        self.ribbon.set_tab_visible(TAB_SHEET, sheet)
        self.ribbon.show_tab(TAB_SHEET if sheet else wanted[0])
        part = doc_type == fileformat.PART
        self._studio_button.setVisible(not part)
        for panel in getattr(self, "_part_only_panels", []):
            panel.setVisible(part)
        for button in getattr(self, "_part_only_buttons", []):
            button.setVisible(part)
        self._sync_separate()
        for panel in getattr(self, "_assembly_only_panels", []):
            panel.setVisible(doc_type == fileformat.ASSEMBLY)

        browser = {fileformat.ASSEMBLY: self.assembly_panel,
                   fileformat.CAM: self.cam_ui.browser,
                   fileformat.DRAWING: self.drawing_ui.browser}.get(
                       doc_type, self.browser)
        self.browser_stack.setCurrentWidget(browser)
        self.browser_dock.setWindowTitle(
            {fileformat.ASSEMBLY: "Assembly", fileformat.CAM: "Sheet",
             fileformat.DRAWING: "Drawing"}.get(doc_type, "Model"))

        if doc_type == fileformat.PART:
            self.toggle_component_tool(None)
            self.toggle_cam_tool(None)
            self.viewport.clear_components()
        else:
            self.viewport.set_shape(None, keep_camera=True)

    # -------------------------------------------------- the open documents

    def _adopt(self, document, doc_type: str) -> session.OpenDocument:
        """Put a freshly made or loaded document into a tab and show it."""
        entry = self.session.add(document, doc_type)
        if hasattr(document, "library"):
            # a part being edited in another tab is what this should place,
            # once Local Update has let it through
            document.library.provider = self._shape_provider
            document.library.live = self._live_document
        if hasattr(document, "part_opener"):
            # adaptive sketches move lines in the parts edited in place
            document.part_opener = self._in_place_document
        if hasattr(document, "component_reader"):
            # its parts' parameters as the window has them: what is open
            # in place or in a tab, else read from the file
            document.component_reader = self._component_for_reading
        self.refresh_tabs()
        self.activate(entry, keep_camera=False)
        # Opening a part is not editing it: publish straight away so nothing
        # that places it claims to be out of date before anything happened.
        if entry.is_part:
            entry.publish()
            self.session.now_open(entry)
        self._sync_update_button()
        self._code_on_open(document)
        # the first document of a session is when the workers start
        # loading, in the background, so they are ready by the time there
        # is an assembly to build or a rebuild to take off the window
        workers.warm()
        self._prime(document)
        return entry

    def activate(self, entry: Optional[session.OpenDocument],
                 keep_camera: bool = True) -> None:
        """Make one open document the one the whole window is editing."""
        if entry is not self.session.active:
            # the keys change tabs with the pointer still on a row, and the
            # tree is gone before it can say the pointer left it
            self._put_out_hovered()
        if entry is None:
            if not self.on_start_page:
                self._stash_section(self.session.active)
            self.session.active = None
            self.show_start_page()
            self.refresh_tabs()
            return
        if self.session.active is entry and not self.on_start_page:
            return
        if self.in_place and entry is not self.session.active:
            # the ghosted machine around the part was drawn for that part
            self._leave_in_place_quietly()

        if self.editor.active:
            self.finish_sketch()
        self.close_dialogs()
        self._stash_camera()
        self._stash_section(self.session.active
                            if not self.on_start_page else None)

        # the part or assembly last worked on: what a drawing's Base View
        # offers first, as Inventor does, since it is nearly always the one
        # the drawing is wanted of
        previous = self.session.active
        if previous is not None and previous.doc_type in (
                fileformat.PART, fileformat.ASSEMBLY):
            self.last_model_entry = previous
        self.session.active = entry
        self.document = entry.document if entry.is_part else Document()
        self.assembly = (entry.document
                         if entry.doc_type == fileformat.ASSEMBLY else None)
        self.cam = (entry.document
                    if entry.doc_type == fileformat.CAM else None)
        self.drawing = (entry.document
                        if entry.doc_type == fileformat.DRAWING else None)
        self.rules_panel.set_document(entry.document)
        if getattr(self, "_rules_opened_itself", False) and not (
                len(getattr(entry.document, "rules", None) or ())
                or any(isinstance(f, CodeFeature) for f in getattr(
                    entry.document, "features", ()) or ())):
            self.rules_dock.hide()
            self._rules_opened_itself = False

        self._set_workspace(entry.doc_type)
        self._activating = True
        try:
            self.show_model()
        finally:
            self._activating = False

        if entry.is_part:
            # Point the browser at this document without doing a full refresh
            # yet: self.rebuild() right below calls _refresh_trees().
            self.browser._doc = self.document
        elif self.in_assembly:
            self.assembly_ui.browser.set_document(self.assembly)
        else:
            self.cam_ui.browser.set_document(self.cam)

        self.viewport.orient_cube()
        restored = self.viewport.restore_camera(entry.camera) if keep_camera \
            else False
        if entry.doc_type == fileformat.ASSEMBLY:
            # parts changed in their own tabs come along on the way back
            # in, so the assembly shows what was just done to them rather
            # than waiting on Local Update
            self._take_part_edits(entry)
        elif entry.doc_type == fileformat.DRAWING \
            and not self._lost_from(entry) \
            and (self.session.stale_sources(entry)
                 or self.session.changed_on_disk(entry)):
            # and a sheet shows them too: its views of a part just edited
            # are drawn again, rough first on a big model, as an assembly
            # takes the edit on the way back in
            names = self._take_part_edits(entry)
            if names:
                self.drawing_ui.update_views(
                    "Updated with %s." % ", ".join(names))
                self.session.record_sources(entry)
        self.rebuild(keep_camera=restored)
        self._restore_section(entry)
        self._show_as_kept()
        # the material and look boxes show this document's, not the one
        # that was in front before (a part opened with Oak said Generic)
        try:
            self.material_bar.set_document(self._material_target())
        except Exception:                               # noqa: BLE001
            pass
        if not restored:
            setup = self._view_setup()
            if self.in_cam:
                self.viewport.set_view("top")
                self.viewport.fit_all()
            elif setup is not None and setup.home:
                # a part opens at the home it was given
                self.go_home(animate=False)
            else:
                self.viewport.fit_all()
        self._update_title()
        self.refresh_tabs()

    def _stash_camera(self) -> None:
        if self.session.active is not None and not self.on_start_page:
            state = self.viewport.camera_state()
            if state is not None:
                self.session.active.camera = state

    def refresh_tabs(self) -> None:
        current = (self.session.active.key if self.session.active
                   and not self.on_start_page else doctabs.HOME)
        self.doc_tabs.reset(self.session.tab_entries(), current)
        self.doc_tabs.setVisible(True)
        self._sync_update_button()

    def _tab_selected(self, key: str) -> None:
        if key == doctabs.HOME:
            self._stash_camera()
            self.show_start_page()
            return
        entry = self.session.by_key(key)
        if entry is not None:
            self.activate(entry)

    def _start_new(self, doc_type: str) -> None:
        if doc_type == fileformat.ASSEMBLY:
            self.new_assembly()
            return
        if doc_type == fileformat.CAM:
            self.new_cam()
            return
        if doc_type == fileformat.DRAWING:
            self.new_drawing()
            return
        if doc_type != fileformat.PART:
            QtWidgets.QMessageBox.information(
                self, fileformat.TYPE_LABELS.get(doc_type, doc_type),
                "The %s document (%s) is implemented in the file format, but "
                "this build has no editor for it yet."
                % (fileformat.TYPE_LABELS.get(doc_type, doc_type).lower(),
                   fileformat.extension_for(doc_type)))
            return
        self.new_document()

    def new_any(self) -> None:
        """Ask what kind of document, rather than assuming a part.

        New used to make a part whatever you were doing, which is wrong
        the moment you have more than one kind of document: somebody in
        an assembly pressing New usually wants another assembly, or a
        drawing of the one they are in.
        """
        from .dialogs import NewDocumentDialog

        picked = NewDocumentDialog.ask(self, self.project_folder())
        if picked is None:
            return
        kind, template = (picked if isinstance(picked, tuple)
                          else (picked, None))
        if kind == fileformat.PART:
            self.new_document(template=template, prompt=template is None)
        elif kind == fileformat.ASSEMBLY:
            self.new_assembly(template=template, prompt=template is None)
        elif kind == fileformat.DRAWING:
            self.new_drawing(template=template, prompt=template is None)
        else:
            self.new_cam()

    def new_document(self, prompt: bool = True, template=None) -> None:
        # ``prompt`` is kept for callers written when only one document could
        # be open at a time; a new document now opens beside the others, so
        # there is nothing to discard.
        # A new part starts with no parameters at all.  It used to come with
        # an example d1 = 50, which the first sketch dimension, also d1,
        # then disagreed with in the table.  Every dimension is a parameter
        # of its own now, so the table fills itself as the part is drawn.
        document = self._from_template(fileformat.PART, Document, prompt,
                                       template)
        if document is None:
            return
        self._adopt(document, fileformat.PART)
        self.status_message.setText(
            "New part. Start a sketch on a plane, or drop in a primitive.")

    def _from_template(self, kind: str, cls, prompt: bool, template=None):
        """A new part or assembly from a template: the one picked in New,
        or, from a New Part or New Assembly button, the standard one in
        the units of Application Options, as Inventor's buttons start from
        its default template without asking.  Blank when there is none."""
        from ..core import templates
        chosen = template
        units = self._project_units()
        if chosen is None and prompt:
            chosen = templates.default_for(kind, units,
                                           self.project_folder())
        if chosen is not None:
            try:
                document = cls.load(chosen.path)
                # a starting point, cut loose from the file it came from
                document.path = ""
                document.modified = False
                return document
            except Exception as exc:
                QtWidgets.QMessageBox.warning(
                    self, "Template",
                    "Could not open the template %s: %s" % (chosen.name, exc))
        document = cls()
        document.units = units
        self._project_up(document)
        return document

    def _project_units(self) -> str:
        """The units a new document starts in: the project's own, if it
        names some, else those of Application Options."""
        try:
            own = self.start_page.projects.active().units
        except Exception:
            own = ""
        return own or prefs.prefs().units

    def _project_up(self, document) -> None:
        """A new document stands the way its project says is up."""
        from ..core import project as core_project
        try:
            up = self.start_page.projects.active().up
        except Exception:
            return
        if up != "Z" and hasattr(document, "view"):
            document.view = core_project.view_for_up(up)

    def send_feedback(self) -> None:
        from .feedback import FeedbackDialog
        FeedbackDialog(self).exec()

    def _offer_resolve(self, document, broken, what: str) -> bool:
        """Ask whether to go and find files that have moved."""
        from .resolvelink import resolve

        answer = QtWidgets.QMessageBox.question(
            self, "Missing %s" % what,
            "%d referenced %s could not be found.\n\nFind them now?"
            % (len(broken), what),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        if answer != QtWidgets.QMessageBox.Yes:
            return False
        fixed = resolve(self, broken, document.base_dir)
        if fixed:
            document.modified = True
            self.status_message.setStyleSheet("")
            self.status_message.setText("Repointed %d reference(s)." % fixed)
        return bool(fixed)

    def new_drawing(self, prompt: bool = True, template=None) -> None:
        """A drawing as its template has it, sheet size and all, without
        asking anything: the template picked in New, or the standard one
        in the units of Application Options."""
        from ..core import templates

        if template is None and prompt:
            template = templates.default_for(fileformat.DRAWING,
                                             prefs.prefs().units,
                                             self.project_folder())
        document = templates.new_from(template)
        if not document.properties.get("Author"):
            document.properties["Author"] = os.environ.get("USERNAME", "")
        # the drawing standard chosen for new drawings, in the Styles
        # Editor, over the template's styles
        try:
            from ..core import drawstd
            drawstd.apply_default(document)
        except Exception:
            pass
        self._adopt(document, fileformat.DRAWING)
        self.drawing_ui.rebuild(keep_view=False)
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "New drawing. Place a base view to put a model on the sheet.")

    def _model_open(self) -> Optional[session.OpenDocument]:
        """The part or assembly in front, or None."""
        entry = None if self.on_start_page else self.session.active
        return entry if entry is not None and entry.doc_type in (
            fileformat.PART, fileformat.ASSEMBLY) else None

    def create_drawing(self) -> None:
        """A drawing of the part or assembly in front, as SolidWorks' Make
        Drawing from Part: its first view on the cursor, and the drawing to
        be saved beside the model by the same name."""
        entry = self._model_open()
        if entry is None:
            return
        if self.in_place:
            self.status_message.setStyleSheet("")
            self.status_message.setText("Finish editing in place first.")
            return
        if not self._out_of_sketch():
            return
        if not entry.document.path and not self.save_document(entry=entry):
            return
        model = os.path.abspath(entry.document.path)
        place, there = beside(model), paired(model)
        if there:
            Box = QtWidgets.QMessageBox
            answer = Box.question(
                self, "Create Drawing",
                "%s is in the same folder already.\n\nOpen it? No makes "
                "another drawing." % os.path.basename(there),
                Box.Yes | Box.No | Box.Cancel, Box.Yes)
            if answer == Box.Yes:
                self.open_path(there)
                return
            if answer != Box.No:
                return
            stem, ext = os.path.splitext(place)
            number = 2
            while os.path.exists(place):
                place = "%s (%d)%s" % (stem, number, ext)
                number += 1
        self.new_drawing()
        if self.drawing is None:
            return
        self.drawing.place = place
        self._update_title()
        self.refresh_tabs()
        self.drawing_ui.place_base_view(model)

    def open_paired_drawing(self, model: str = "") -> bool:
        """The drawing of the same name beside a model: Inventor's Open
        Drawing."""
        entry = self._model_open()
        model = model or (entry.document.path if entry is not None else "")
        path = paired(model)
        return bool(path) and self.open_path(path)

    def open_drawing(self, path: str) -> bool:
        """Open a .icdraw, reporting any model it can no longer find."""
        from ..core.drawing import DrawingDocument

        try:
            document = DrawingDocument.load(path)
        except fileformat.FileFormatError as exc:
            QtWidgets.QMessageBox.critical(self, "Cannot open", str(exc))
            return False
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Open failed", str(exc))
            return False

        self._adopt(document, fileformat.DRAWING)
        self.start_page.remember(path, fileformat.DRAWING)
        report = self.drawing_ui.rebuild(keep_view=False)

        broken = document.broken_links()
        if broken and self._offer_resolve(document, broken, "models"):
            report = self.drawing_ui.rebuild(force=True)
            broken = document.broken_links()
        if broken:
            QtWidgets.QMessageBox.warning(
                self, "Missing models",
                "%s could not find %d of the models it draws:\n\n  %s\n\n"
                "The views it already had are still on the sheet."
                % (os.path.basename(path), len(broken),
                   "\n  ".join(b.describe() for b in broken[:8])))
        else:
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Opened %s  -  %s" % (os.path.basename(path),
                                      report.message if report else ""))
        return True

    def new_cam(self, prompt: bool = True) -> None:
        self._adopt(CamDocument(), fileformat.CAM)
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "New CAM sheet. Set the stock and tool, then add the flat parts "
            "to cut.")

    def new_assembly(self, prompt: bool = True, template=None) -> None:
        assembly = self._from_template(fileformat.ASSEMBLY,
                                       AssemblyDocument, prompt, template)
        if assembly is None:
            return
        self._adopt(assembly, fileformat.ASSEMBLY)
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "New assembly. Place a component to begin - the first one is "
            "grounded automatically.")

    def _place_chosen(self, key: str) -> None:
        """The Place button, or one of the variants under its arrow."""
        if key == "library":
            self.place_from_library()
        elif key == "origin":
            self.assembly_ui.place_component(at_origin=True)
        else:
            self.assembly_ui.place_component()

    def place_from_library(self) -> None:
        """Standard parts by category, as Place from Content Center."""
        from .library_dialog import LibraryDialog

        dialog = LibraryDialog(self)
        self._library_dialog = dialog
        dialog.exec()
        self._library_dialog = None
        if dialog.place_file:
            self.assembly_ui.place_component()
        elif dialog.chosen:
            self.assembly_ui.place_standard(dialog.chosen)
        elif dialog.chosen_file:
            self.assembly_ui.place_library_file(dialog.chosen_file)
        elif dialog.edit_family:
            if self.open_path(dialog.edit_family):
                self.make_part_family()

    def new_part_for_assembly(self) -> None:
        """Start a part in its own tab, to be placed in this assembly."""
        self.new_document(prompt=False)
        self.status_message.setText(
            "New part in its own tab. Save it, then place it in the assembly.")

    # -- sheet metal ------------------------------------------------------

    def assign_name(self, shape, current: str = "",
                    name: Optional[str] = None) -> bool:
        """Assign Name to a face, edge or corner of the part."""
        if name is None:
            name, ok = QtWidgets.QInputDialog.getText(
                self, "Assign Name", "Name:", QtWidgets.QLineEdit.Normal,
                current)
            if not ok:
                return False
        before = dict(self.document.named_entities)
        try:
            if current and current != name.strip():
                self.document.remove_name(current)
            self.document.assign_name(name, shape)
        except ValueError as exc:
            self.document.named_entities = before
            self.status_message.setStyleSheet("color: %s;" % C.error)
            self.status_message.setText("Cannot name it: %s." % exc)
            return False
        # recorded as it was, so Ctrl+Z takes the name off again
        after = dict(self.document.named_entities)
        self.document.named_entities = before
        self.document.push_undo()
        self.document.named_entities = after
        self._update_title()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Named %s: a rule reads it as named(\"%s\")."
            % (name.strip(), name.strip()))
        return True

    def remove_name(self, name: str) -> None:
        self.document.push_undo()
        self.document.remove_name(name)
        self._update_title()
        self.status_message.setStyleSheet("")
        self.status_message.setText("Name %s deleted." % name)

    # -- the Frame Generator -----------------------------------------------

    def insert_frame(self):
        """Insert Frame: members on a skeleton's lines, Inventor's way."""
        from .frames_ui import InsertFrameDialog
        if self.assembly is None:
            return None
        dialog = InsertFrameDialog(self)
        self.frame_dialog = dialog
        dialog.show()
        return dialog

    def insert_pipe(self):
        """Insert Pipe: Insert Frame set to a copper tube, whose picked
        lines become runs bent at the corners."""
        from .frames_ui import InsertFrameDialog
        if self.assembly is None:
            return None
        dialog = InsertFrameDialog(self, pipe=True)
        self.frame_dialog = dialog
        dialog.show()
        return dialog

    def pipe_corners(self):
        """Pipe Corners: piping mode on or off, a small button on every
        pipe corner in the view to make it a bend or an elbow fitting."""
        from .pipe_corners_ui import PipeCornersMode
        if getattr(self, "corners_mode", None) is None:
            self.corners_mode = PipeCornersMode(self)
        self.corners_mode.toggle()
        return self.corners_mode

    def pipe_cut_list(self):
        """The cut list of every pipe in the frames here."""
        from .frames_ui import CutListDialog
        if self.assembly is None:
            return None
        dialog = CutListDialog(self)
        self.cut_list_dialog = dialog
        dialog.show()
        return dialog

    def frame_analysis(self):
        """Frame Analysis: a frame's beams, loaded and solved."""
        from .frame_analysis_ui import FrameAnalysisDialog, frames_in
        if self.assembly is None:
            return None
        found = frames_in(self.assembly)
        if not found:
            self.status_message.setText(
                "There is no frame here to analyse: Insert Frame first.")
            return None
        dialog = FrameAnalysisDialog(self, found)
        self.frame_analysis_dialog = dialog
        dialog.show()
        return dialog

    def _tree_frame_members(self):
        """The frame and its members picked in the assembly tree."""
        try:
            return self.assembly_ui.browser.selected_frame_members()
        except Exception:
            return 0, []

    def change_frame(self, frame_oid: int = 0, member_ids=None):
        """Change Frame on members, picked in the tree or after in the
        view."""
        from .frames_ui import InsertFrameDialog
        if self.assembly is None:
            return None
        if member_ids is None:
            frame_oid, member_ids = self._tree_frame_members()
        dialog = InsertFrameDialog(self, change=(frame_oid, list(member_ids)))
        self.frame_dialog = dialog
        dialog.show()
        return dialog

    def frame_end_plate(self):
        from .frames_ui import EndPlateDialog
        if self.assembly is None:
            return None
        self.frame_dialog = EndPlateDialog(self, *self._tree_frame_members())
        self.frame_dialog.show()
        return self.frame_dialog

    def end_treatment(self, kind: str, frame_oid: int = 0, member_ids=None):
        """Miter, Corner Joint, Trim - Extend, Notch or Lengthen - Shorten,
        on members picked in the tree or after in the view."""
        from .frames_ui import EndTreatmentDialog
        if self.assembly is None:
            return None
        if member_ids is None:
            frame_oid, member_ids = self._tree_frame_members()
        dialog = EndTreatmentDialog(self, kind, frame_oid, list(member_ids))
        self.frame_dialog = dialog
        dialog.show()
        return dialog

    def open_frame_member(self, frame_oid: int, member_id: int):
        """A frame member's part opened in a tab of its own, to work on
        like any part: holes, cuts, whatever it needs.  The Frame
        Generator only ever changes its Frame Member feature, so what is
        added after stays."""
        from .frames_ui import load_frame
        try:
            frame_doc = load_frame(self.assembly, frame_oid)
        except (ValueError, OSError) as exc:
            self.status_message.setText(str(exc))
            return None
        member = frame_doc.frame.member(member_id) \
            if frame_doc.frame is not None else None
        if member is None or not member.part:
            return None
        path = os.path.join(frame_doc.base_dir, member.part)
        if not os.path.exists(path):
            self.status_message.setText("%s is not there." % member.part)
            return None
        self.open_path(path)
        return path

    def frame_action(self, what: str, frame_oid: int = 0, member_ids=None):
        """What the tree's Frame Generator menu asked for."""
        if member_ids is None:
            frame_oid, member_ids = self._tree_frame_members()
        if what == "change":
            return self.change_frame(frame_oid, member_ids)
        if what == "open":
            return self.open_frame_member(frame_oid, member_ids[0]) \
                if member_ids else None
        if what == "remove":
            from .frames_ui import remove_end_treatments
            if not frame_oid or not member_ids:
                self.status_message.setText(
                    "Pick the members in the tree first.")
                return 0
            gone = remove_end_treatments(self, frame_oid, member_ids)
            self.status_message.setStyleSheet("")
            self.status_message.setText("%d end treatment%s removed."
                                        % (gone, "" if gone == 1 else "s"))
            return gone
        return self.end_treatment(what, frame_oid, member_ids)

    def profile_library(self):
        from .frames_ui import ProfileLibraryDialog
        dialog = ProfileLibraryDialog(self)
        self.library_dialog = dialog
        dialog.show()
        return dialog

    def rename_solid(self, name: str, label: str) -> bool:
        """Rename a solid on screen; whatever uses it carries on."""
        before = dict(self.document.solid_labels)
        try:
            self.document.rename_solid(name, label)
        except ValueError as exc:
            self.status_message.setStyleSheet("color: %s;" % C.error)
            self.status_message.setText("Cannot rename it: %s." % exc)
            return False
        # recorded as it was, so Ctrl+Z takes the name back
        after = dict(self.document.solid_labels)
        self.document.solid_labels = before
        self.document.push_undo()
        self.document.solid_labels = after
        self._refresh_trees()
        self._update_title()
        self.status_message.setStyleSheet("")
        self.status_message.setText("Solid renamed %s." % label)
        return True

    def _is_sheet_metal(self) -> bool:
        document = getattr(self, "document", None)
        return getattr(document, "sheet_metal", None) is not None

    def _sync_sheet_tab(self, show: bool = False) -> None:
        on = self.in_part and self._is_sheet_metal()
        if not on and self.flat_mode:
            self.flat_mode = False
            self.ribbon.set_tab_visible(TAB_FLAT, False)
            self.rebuild()
        self.ribbon.set_tab_visible(TAB_SHEET, on)
        if on and show:
            self.ribbon.show_tab(TAB_SHEET)
        elif not on:
            self.ribbon.show_tab(TAB_MODEL)

    def convert_to_sheet_metal(self) -> None:
        """Inventor's Convert to Sheet Metal: same file, same features,
        and the Sheet Metal tab.  A part with a body already, a STEP file
        opened, asks for its base face first, as Inventor does, and takes
        its thickness from there."""
        from ..core import sheetmetal
        if not self.in_part or self._is_sheet_metal():
            self._sync_sheet_tab(show=True)
            return
        if self.editor.active:
            self.finish_sketch()
        if self.document.shape is not None:
            from .sheetmetal_ui import SheetMetalConvertDialog
            self.convert_dialog = SheetMetalConvertDialog(self.document, self)
            self.convert_dialog.accepted.connect(self._convert_from_face)
            self.convert_dialog.finished.connect(
                lambda _r: self.set_pick_mode(None))
            self.set_pick_mode("face")
            self.convert_dialog.show()
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Select the base face: the thickness is measured from it "
                "and the flat pattern lies on it.")
            return
        self._converted(lambda: sheetmetal.convert(self.document))

    def _convert_from_face(self) -> None:
        from ..core import sheetmetal
        dialog = self.convert_dialog
        face = dialog.face
        thickness, radius, k = dialog.values()
        self._converted(lambda: sheetmetal.convert(
            self.document, thickness=thickness, base_face=face,
            bend_radius=radius, k_factor=k))

    def _converted(self, convert) -> None:
        from ..core import units as unitlib
        self.document.push_undo()
        convert()
        self.rebuild()
        self._sync_sheet_tab(show=True)
        self._update_title()
        self._converted_said = "Converted to sheet metal, %s thick: Sheet " \
            "Metal Defaults change it." % unitlib.length_text(
                self.document.parameter_scope().get("Thickness", 0.0),
                self.document.units)
        self.status_message.setStyleSheet("")
        self.status_message.setText(self._converted_said)

    def convert_to_standard(self) -> None:
        from ..core import sheetmetal
        if not self._is_sheet_metal():
            return
        self.document.push_undo()
        if self.flat_mode:
            self.exit_flat()
        sheetmetal.convert_to_standard(self.document)
        self._sync_sheet_tab()
        self._update_title()
        self.status_message.setStyleSheet("")
        self.status_message.setText("Converted to a standard part.")

    def edit_sheet_metal_defaults(self) -> None:
        from .sheetmetal_ui import SheetMetalDefaultsDialog
        if not self._is_sheet_metal():
            return
        self.document.push_undo()
        dialog = SheetMetalDefaultsDialog(self.document, self)
        self.sheet_defaults_dialog = dialog
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.rebuild()
            self._update_title()
            if self.status_message.text() == self._converted_said:
                self.status_message.setText("")     # another thickness now

    # what the status line said of the sheet a part was made into
    _converted_said = "Converted"

    # -- the flat pattern, as its own environment ------------------------

    flat_mode = False
    _flat_failure = ""

    def enter_flat(self) -> bool:
        """Lay the part flat in the view, with the Flat Pattern tab, as
        Inventor's Flat Pattern environment does."""
        from ..core import sheetmetal
        from ..core.kernel import KernelError
        if not self._is_sheet_metal():
            return False
        if self.editor.active:
            self.finish_sketch()
        try:
            sheetmetal.flat_pattern(self.document)
        except (KernelError, Exception) as exc:
            QtWidgets.QMessageBox.warning(self, "Flat Pattern",
                                          "Cannot lay it flat: %s" % exc)
            return False
        self.flat_mode = True
        self.ribbon.set_tab_visible(TAB_FLAT, True)
        self.ribbon.show_tab(TAB_FLAT)
        self.rebuild(keep_camera=False)
        self.viewport.set_view("top")
        self.viewport.fit_all()
        return True

    def exit_flat(self) -> None:
        if not self.flat_mode:
            return
        self.flat_mode = False
        self.ribbon.set_tab_visible(TAB_FLAT, False)
        self.ribbon.show_tab(TAB_SHEET if self._is_sheet_metal()
                             else TAB_MODEL)
        self.rebuild(keep_camera=False)
        self.viewport.set_view("iso")
        self.viewport.fit_all()

    def _show_again(self, document) -> None:
        """A part drawn again for its looks alone: laid flat while the
        flat pattern is what is on screen, else folded."""
        if self.flat_mode and document is self.document:
            self._show_flat(True)
            return
        self.viewport.set_shape(document.shown_shape(), keep_camera=True,
                                appearance=document.material_appearance)

    def _show_flat(self, keep_camera: bool) -> None:
        from ..core import sheetmetal
        from ..core.kernel import KernelError
        try:
            flat = sheetmetal.flat_pattern(self.document)
        except (KernelError, Exception) as exc:
            self.flat_mode = False
            self.ribbon.set_tab_visible(TAB_FLAT, False)
            self.status_message.setStyleSheet("color: %s;" % C.error)
            self.status_message.setText("The flat pattern failed: %s" % exc)
            self._flat_failure = self.status_message.text()
            self.viewport.set_shape(self.document.shown_shape(),
                                    keep_camera=keep_camera,
                                    appearance=self.document
                                    .material_appearance)
            return
        self._flat = flat
        self.viewport.set_shape(flat.solid, keep_camera=keep_camera,
                                appearance=self.document.material_appearance)
        from .sheetmetal_ui import show_bend_lines
        show_bend_lines(self.viewport, flat)
        length, width = flat.extents()
        self.status_message.setStyleSheet("")
        if flat.bends:
            ways = flat.bend_ways()
            self.status_message.setText(
                "Flat pattern: %.3f x %.3f, %d bend(s) up (chain lines), "
                "%d down (dashed lines).%s"
                % (length, width, ways.count("up"), ways.count("down"),
                   "".join(" Note: %s." % n for n in flat.left_out)))
            return
        self.status_message.setText(
            "Flat pattern: %.3f x %.3f, %d bend(s).%s"
            % (length, width, len(flat.bends),
               "".join(" Note: %s." % n for n in flat.left_out)))

    def edit_flat_feature(self, index: int = -1) -> bool:
        """Add a Bend Perforation to the flat pattern, or edit one."""
        from ..core import sheetmetal
        from .sheetmetal_ui import BendPerforationDialog
        if not self._is_sheet_metal():
            return False
        if not self.flat_mode and not self.enter_flat():
            return False
        features = self.document.sheet_metal.flat_features
        existing = features[index] if 0 <= index < len(features) else None
        feature = sheetmetal.FlatFeature.from_dict(
            existing.to_dict()) if existing else sheetmetal.FlatFeature()
        if existing is None:
            taken = {f.name for f in features}
            number = 1
            while "Bend Perforation%d" % number in taken:
                number += 1
            feature.name = "Bend Perforation%d" % number
        dialog = BendPerforationDialog(self.document, feature, self,
                                       index if existing else -1)
        self.perforation_dialog = dialog
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return False
        self.document.push_undo()
        if existing is None:
            features.append(dialog.feature)
        else:
            features[index] = dialog.feature
        self.document.modified = True
        self.rebuild()
        self._update_title()
        return True

    def _flat_requested(self, action: str, index: int) -> None:
        if action == "open":
            self.enter_flat()
        elif action == "dxf":
            if self.flat_mode or self.enter_flat():
                self.show_flat_pattern()
        elif action == "edit":
            self.edit_flat_feature(index)
        elif action in ("suppress", "delete"):
            features = self.document.sheet_metal.flat_features
            if not 0 <= index < len(features):
                return
            self.document.push_undo()
            if action == "delete":
                del features[index]
            else:
                features[index].suppressed = not features[index].suppressed
            self.document.modified = True
            self.rebuild()
            self._update_title()

    def show_flat_pattern(self) -> None:
        from ..core import sheetmetal
        from ..core.kernel import KernelError
        from .sheetmetal_ui import FlatPatternDialog
        if not self._is_sheet_metal():
            return
        try:
            flat = sheetmetal.flat_pattern(self.document)
        except (KernelError, Exception) as exc:
            QtWidgets.QMessageBox.warning(self, "Flat Pattern",
                                          "Cannot lay it flat: %s" % exc)
            return
        dialog = FlatPatternDialog(self.document, flat, self)
        self.flat_pattern_dialog = dialog
        dialog.exec()

    def document_settings(self) -> None:
        """This file's own settings: units, how it is looked at, a
        drawing's standard."""
        from .docsettings_ui import open_dialog
        open_dialog(self)

    def save_as_template(self) -> None:
        """The file on screen saved into the Templates folder."""
        if self.in_drawing:
            self.drawing_ui.save_as_template()
            return
        from ..core import templates
        document = self.active_document
        if document is None:
            return
        name, ok = QtWidgets.QInputDialog.getText(
            self, "Save as Template", "Template name:")
        if not ok or not name.strip():
            return
        try:
            written = templates.save_copy_as_template(document, name)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Save as Template", str(exc))
            return
        self.status_message.setStyleSheet("")
        self.status_message.setText("Saved the template %s"
                                    % os.path.basename(written))

    def edit_preferences(self) -> None:
        """Who you are, and how you want it to look."""
        from .prefs_ui import open_dialog

        open_dialog(self, self._preferences_applied)

    def quick_setup(self) -> None:
        """The mouse, the text size and the look, tried on a part."""
        from .quicksetup import open_setup
        open_setup(self)

    def _watch_system_theme(self) -> None:
        """A scheme that follows the system says so when the system turns
        light or dark while InventCraft is open (FreeCAD #29297)."""
        try:
            hints = QtGui.QGuiApplication.styleHints()
            hints.colorSchemeChanged.connect(self._system_theme_changed)
        except Exception:
            pass

    def _system_theme_changed(self, *_args) -> None:
        from ..core import prefs as user_prefs
        from . import theme
        chosen = user_prefs.prefs().theme
        if not chosen.endswith(theme.SYSTEM_SUFFIX):
            return
        if theme.resolve(chosen) == theme.current_theme():
            return
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "The system turned %s: InventCraft follows it the next time it "
            "starts." % ("dark" if theme.system_is_dark() else "light"))

    def _preferences_applied(self) -> None:
        """Repaint with whatever Preferences just changed."""
        # first: it needs nothing on screen, which the lines after do
        self.agent_bridge.apply_preferences()
        self.recovery.apply_preferences()
        self.apply_shortcuts()
        self._show_trade()              # the level may have changed
        self._place_tools()
        self.viewport.apply_background()
        self.viewport.sync_cube_size()
        if self.editor.active:
            self.editor.render()
        if self.in_cam:
            self.cam_ui.draw()          # its lines go by the scheme
        for mill in getattr(self, "_mill_windows", {}).values():
            if mill.isVisible() and mill.results:
                mill.draw_paths()       # and so do these
        self.viewport.redraw()

    def _sync_file_menu(self) -> None:
        """Grey the entries that need a document, when there is not one."""
        has = not self.on_start_page and self.session.active is not None
        needs_document = ("Save", "Save As...", "Save All", "Close",
                          "Close All", "Close Others",
                          "Versions...", "Import...",
                          "Export...",
                          "Parameters...", "icProperties...",
                          "Save as Template...", "Document Settings...",
                          "Pack and Go...")
        for action in self.file_menu.actions():
            label = self.file_menu.name_of(action)
            if label in needs_document:
                action.setEnabled(has)
            elif label == "Print...":
                action.setEnabled(has and self.in_drawing)
            elif label == FROM_PART:
                action.setEnabled(bool(self._model_open()))
                said = FROM_ASSEMBLY if self.in_assembly else FROM_PART
                action.setText(i18n.tr(said))
                self.file_menu.said[FROM_PART] = said
            elif label == "Open Drawing":
                model = self._model_open()
                action.setEnabled(bool(
                    model and paired(model.document.path)))
            elif label == "Save Copy As Part...":
                # an assembly into one part: only with an assembly open
                action.setEnabled(has and self.in_assembly)

    def save_copy_as_part(self, path: str = "") -> str:
        """The open assembly as one part, each component a body of it in
        its own appearance (Inventor's Shrinkwrap): one file to send, to
        render or to put on the loading screen.  The path written, or ""."""
        from ..core import asm_to_part
        asm = self.assembly if self.in_assembly else None
        if asm is None:
            QtWidgets.QMessageBox.information(
                self, "Save Copy As Part",
                "Open an assembly first: this saves an assembly as one "
                "part, each of its components a body.")
            return ""
        if not path:
            start = os.path.splitext(asm.path or self.project_folder())[0] \
                if asm.path else self.project_folder()
            suggested = (start + " (one part).icpart") if asm.path \
                else os.path.join(start or "", "Assembly as part.icpart")
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Save Copy As Part", suggested,
                fileformat.type_filter(fileformat.PART))
            if not path:
                return ""
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            doc = asm_to_part.as_part(asm)
            doc.properties["Description"] = (
                "Saved from the assembly %s" % asm.title)
            written = doc.save(path, thumbnail=self._thumbnail())
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "Save Copy As Part",
                                          str(exc))
            return ""
        QtWidgets.QApplication.restoreOverrideCursor()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Saved %s: %d bodies, one file, no links back to the parts."
            % (os.path.basename(written), len(doc.bodies)))
        return written

    def pack_and_go(self) -> None:
        """Inventor's Pack and Go: the open file and everything it uses,
        with the project's drawings of them if wanted, in one zip."""
        from ..core import packandgo
        entry = self.session.active
        if entry is None:
            return
        if not entry.document.path and not self.save_document(entry=entry):
            return
        if entry.modified and not self.save_document(entry=entry):
            return
        path = entry.document.path
        target, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Pack and Go",
            os.path.splitext(path)[0] + " (packed).zip", "Zip (*.zip)")
        if not target:
            return
        drawings = QtWidgets.QMessageBox.question(
            self, "Pack and Go",
            "Also pack the drawings in this project that draw any of the "
            "files?", QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
        ) == QtWidgets.QMessageBox.Yes
        try:
            report = packandgo.pack(path, target, drawings,
                                    self.project_folder() or None)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Pack and Go", str(exc))
            return
        note = "Packed %s into %s." % (report.summary(),
                                       os.path.basename(target))
        if report.missing:
            note += "\n\nNot found, so not packed:\n  " + "\n  ".join(
                os.path.basename(m) for m in report.missing[:10])
        QtWidgets.QMessageBox.information(self, "Pack and Go", note)

    def show_versions(self):
        """Versions of the open file: check in, history, branches."""
        from .versions_ui import VersionsDialog
        entry = self.session.active
        if entry is None:
            return None
        if not entry.document.path and not self.save_document(entry=entry):
            return None
        dialog = VersionsDialog(self, entry.document.path)
        self.versions_dialog = dialog
        dialog.show()
        return dialog

    def save_versioned(self, path: str) -> bool:
        """The file saved, if it is open with unsaved changes, so what is
        checked in or switched from is what is on screen."""
        entry = self.session.by_path(path)
        if entry is not None and entry.modified:
            return self.save_document(entry=entry)
        return True

    def reload_from_disk(self, path: str) -> None:
        """Open a file again from disk after Versions put another version
        in its place: the tab closed without asking and opened anew."""
        entry = self.session.by_path(path)
        if entry is not None:
            entry.document.modified = False
            self.close_entry(entry)
        self.open_path(path)

    def choose_project(self) -> None:
        """Pick which project the work goes into, from anywhere in the app."""
        self.start_page.choose_project()

    def project_folder(self) -> str:
        """Where the active project keeps its documents.

        Every file dialog starts here, so saving a new part lands it in the
        project rather than wherever the last unrelated dialog happened to
        be pointed.
        """
        try:
            return self.start_page.projects.active().folder
        except Exception:
            return ""

    def in_project(self, filename: str) -> str:
        folder = self.project_folder()
        return os.path.join(folder, filename) if folder else filename

    def open_document(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open", self.project_folder(), fileformat.open_filter())
        if not path:
            return
        self.open_path(path)

    def open_path(self, path: str) -> bool:
        """Open an InventCraft document, reporting exactly why if we cannot.

        A file that is already open is not loaded twice: the window switches
        to its tab.  That is what makes editing a part from inside an
        assembly land you in the part you already had open rather than on a
        second, diverging copy of it.
        """
        already = self.session.by_path(path)
        if already is not None:
            self.activate(already)
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "%s is already open." % os.path.basename(path))
            return True
        if os.path.splitext(path)[1].lower() in stepimport.FOREIGN:
            return self.open_foreign(path)
        from ..core import plugins as _plugins
        if _plugins.format_for(path) is None:
            off = _plugins.registry().switched_off_for(path)
            if off is not None and QtWidgets.QMessageBox.question(
                    self, "Open %s" % os.path.basename(path),
                    "%s files are opened by the %s plugin, which comes "
                    "with InventCraft and is switched off.\n\nSwitch it "
                    "on? (Plugins tab > Manage Plugins switches it off "
                    "again.)" % (os.path.splitext(path)[1].lower(),
                                 off.name),
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                    QtWidgets.QMessageBox.Yes) == QtWidgets.QMessageBox.Yes:
                _plugins.switch(off.id, True)
                from . import plugins_ui
                plugins_ui.build_tabs(self)
                self._sync_plugin_tabs()
        if _plugins.format_for(path) is not None:
            return self.open_plugin_format(path)
        from ..core import meshimport
        if meshimport.is_mesh(path):
            # an STL, OBJ or 3MF opened: a new part holding it, asked how
            self.new_document(prompt=False)
            return self.import_mesh(path) is not None

        try:
            manifest = fileformat.peek(path)
        except fileformat.UnsupportedVersionError as exc:
            QtWidgets.QMessageBox.warning(self, "Newer file", str(exc))
            return False
        except fileformat.FileFormatError as exc:
            QtWidgets.QMessageBox.critical(self, "Cannot open", str(exc))
            return False

        if manifest is not None and manifest.type == fileformat.ASSEMBLY:
            return self.open_assembly(path)
        if manifest is not None and manifest.type == fileformat.CAM:
            return self.open_cam(path)
        if manifest is not None and manifest.type == fileformat.DRAWING:
            return self.open_drawing(path)

        if manifest is not None and manifest.type != fileformat.PART:
            label = fileformat.TYPE_LABELS.get(manifest.type, manifest.type)
            QtWidgets.QMessageBox.information(
                self, "Not a part",
                "%s is an InventCraft %s.\n\nThis build edits parts (%s), assemblies "
                "(%s) and CAM sheets (%s). The file itself is valid and will "
                "open once %s editing is added."
                % (os.path.basename(path), label,
                   fileformat.EXTENSIONS[fileformat.PART],
                   fileformat.EXTENSIONS[fileformat.ASSEMBLY],
                   fileformat.EXTENSIONS[fileformat.CAM], label.lower()))
            return False

        try:
            document = self._kept_in_place(path) or Document.load(path)
        except fileformat.FileFormatError as exc:
            QtWidgets.QMessageBox.critical(self, "Cannot open", str(exc))
            return False
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Open failed", str(exc))
            return False

        self._adopt(document, fileformat.PART)
        self.start_page.remember(path, fileformat.PART)

        if document.migrated_from is not None:
            source = "schema %d" % document.migrated_from
            self.status_message.setText(
                "Opened %s and brought it forward from %s - use Save As to "
                "store it as an InventCraft part."
                % (os.path.basename(path), source))
        else:
            self.status_message.setText("Opened %s" % os.path.basename(path))
        return True

    def open_assembly(self, path: str) -> bool:
        """Open an .icasm, reporting broken links rather than hiding them."""
        try:
            document = self._kept_in_place(path) or AssemblyDocument.load(path)
        except fileformat.FileFormatError as exc:
            QtWidgets.QMessageBox.critical(self, "Cannot open", str(exc))
            return False
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Open failed", str(exc))
            return False

        self._adopt(document, fileformat.ASSEMBLY)
        report = document.last_report
        self.start_page.remember(path, fileformat.ASSEMBLY)

        broken = document.broken_links()
        if broken and self._offer_resolve(document, broken, "components"):
            self.assembly_ui.rebuild(keep_camera=False)
            broken = document.broken_links()
        if broken:
            QtWidgets.QMessageBox.warning(
                self, "Missing components",
                "%s could not find %d of its components:\n\n  %s\n\nThe rest "
                "of the assembly has opened. Use Replace on a component to "
                "point it at the file's new home."
                % (os.path.basename(path), len(broken),
                   "\n  ".join(b.describe() for b in broken[:8])))
        else:
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Opened %s  -  %s" % (os.path.basename(path), report.message))
        return True

    def open_cam(self, path: str) -> bool:
        """Open a .iccam, reporting any part it can no longer find."""
        try:
            document = CamDocument.load(path)
        except fileformat.FileFormatError as exc:
            QtWidgets.QMessageBox.critical(self, "Cannot open", str(exc))
            return False
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Open failed", str(exc))
            return False

        self._adopt(document, fileformat.CAM)
        report = document.last_report
        self.start_page.remember(path, fileformat.CAM)

        broken = document.broken_links()
        if broken and self._offer_resolve(document, broken, "parts"):
            self.cam_ui.rebuild(keep_camera=False)
            broken = document.broken_links()
        if broken:
            QtWidgets.QMessageBox.warning(
                self, "Missing parts",
                "%s could not find %d of the parts it cuts:\n\n  %s\n\nThe "
                "rest of the sheet has opened."
                % (os.path.basename(path), len(broken),
                   "\n  ".join(b.describe() for b in broken[:8])))
        else:
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Opened %s  -  %s" % (os.path.basename(path), report.message))
        return True

    def save_document(self, as_new: bool = False,
                      entry: Optional[session.OpenDocument] = None) -> bool:
        entry = entry or self.session.active
        if entry is None:
            return False
        if entry is not self.session.active:
            self.activate(entry)
        elif not self._out_of_sketch():
            return False

        document = entry.document
        path = document.path
        if as_new and self.in_drawing and document is self.drawing:
            # Save As offers PDF, DXF, SVG and PNG beside the drawing's own
            # type, as a copy, with Options; the drawing's own saves it
            ui = self.drawing_ui
            ui._save_as_path = ""
            if ui.export_as("", "Save As",
                            native=fileformat.save_filter(
                                document.doc_type).split(";;")[0]):
                return False
            path = ui._save_as_path
            if not path:
                return False
        elif as_new and getattr(document, "shape", None) is not None \
                and document.doc_type in (fileformat.PART,
                                          fileformat.ASSEMBLY):
            from .export_dialog import (ASSEMBLY_FORMATS, SHAPE_FORMATS,
                                        ExportFileDialog, write_shape)
            dialog = ExportFileDialog(
                self, "Save As", self.in_project(
                    document.title
                    + fileformat.extension_for(document.doc_type)),
                ASSEMBLY_FORMATS if document.doc_type == fileformat.ASSEMBLY
                else SHAPE_FORMATS, native=fileformat.save_filter(
                    document.doc_type).split(";;")[0],
                frames=self._ucs_frames())
            chosen, kind, options = dialog.run()
            if not chosen:
                return False
            if kind:
                # a copy as STEP, STL...: the part itself stays as it is
                try:
                    write_shape(document.shape, chosen, kind, options,
                                document)
                except Exception as exc:
                    QtWidgets.QMessageBox.critical(self, "Save failed",
                                                   str(exc))
                    return False
                self.status_message.setText("Saved a copy as %s%s" % (
                    os.path.basename(chosen),
                    ", with " + options.said if options.said else ""))
                return True
            path = chosen
        elif as_new and isinstance(document, AssemblyDocument):
            # Save As on an assembly offers it as one part as well, each
            # component a body in its own colours (Save Copy As Part)
            from .export_dialog import ASSEMBLY_AS_PART, ExportFileDialog
            dialog = ExportFileDialog(
                self, "Save As", self.in_project(
                    document.title
                    + fileformat.extension_for(document.doc_type)),
                ASSEMBLY_AS_PART, native=fileformat.save_filter(
                    document.doc_type).split(";;")[0])
            chosen, kind, _options = dialog.run()
            if not chosen:
                return False
            if kind == "icpart":
                return bool(self.save_copy_as_part(chosen))
            path = chosen
        elif as_new or not path:
            # only a drawing knows a place; an assembly's is a command
            place = getattr(document, "place", "")
            suggested = place if place and isinstance(place, str) \
                else self.in_project(
                document.title + fileformat.extension_for(document.doc_type))
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Save %s" % fileformat.TYPE_LABELS.get(
                    document.doc_type, "Part"), suggested,
                fileformat.save_filter(document.doc_type))
            if not path:
                return False
        self._run_event_rules(document, "before_save")
        if entry.doc_type == fileformat.DRAWING \
                and not self.session.is_stale(entry):
            self.drawing_ui.generator.level(document, {
                os.path.normcase(os.path.abspath(e.path))
                for e in self.session.documents
                if e.is_part and e.path and e.modified})
        try:
            written = document.save(path, thumbnail=self._thumbnail())
        except Exception as exc:
            # a folder closed to us answers with words that do not help
            from ..core import project as core_project
            from .projects import trouble_text
            folder = os.path.dirname(os.path.abspath(path))
            why = core_project.write_trouble(folder) \
                if os.path.isdir(folder) else core_project.MISSING
            QtWidgets.QMessageBox.critical(
                self, "Save failed", str(exc) + (
                    "\n\n" + trouble_text(why, folder) if why else ""))
            return False
        if hasattr(document, "held_stamp"):
            # an assembly holds this one too: the file is this window's own
            # work, not something written somewhere else
            document.held_stamp = self._stamp(written)
            self._saved_under(document, written)
        also = (self._save_components()
                if isinstance(document, AssemblyDocument) else [])
        self._update_title()
        self.start_page.remember(written, document.doc_type)
        self.refresh_tabs()
        self.recovery.settled()
        self.status_message.setText(
            "Saved %s" % os.path.basename(written)
            + (", and %s" % ", ".join(also) if also else ""))
        return True

    def save_key(self, key: str) -> None:
        self.save_document(entry=self.session.by_key(key))

    # ------------------------------------------------------------- closing

    def close_key(self, key: str) -> None:
        self.close_entry(self.session.by_key(key))

    def _out_of_sketch(self) -> bool:
        """Finish the sketch being edited, if there is one, before its
        document is saved or closed.  False when told not to.

        While it is edited the part is rolled back to it, and a file saved
        then opened again with everything after the sketch left out."""
        if not self.editor.active:
            return True
        from . import leave_sketch
        if not leave_sketch.may_leave(self):
            return False
        self.finish_sketch()
        return not self.editor.active

    def close_entry(self, entry: Optional[session.OpenDocument]) -> bool:
        """Close one tab, offering to save it first."""
        if entry is None:
            return True
        if entry is self.session.active and not self._out_of_sketch():
            return False
        # a part that another open assembly holds too stays held for it
        parts = self._unsaved_parts(entry, [
            other for other in self.session.documents if other is not entry])
        if not self._ask_to_save(entry, parts):
            return False

        dependents = self.session.dependents_of(entry)
        was_active = self.session.active is entry
        self.session.remove(entry)
        # what an assembly held of it goes with the tab: saved, it is in the
        # file, and discarded, it is not to come back from here
        for key, held in list(self._in_place_docs.items()):
            if held is entry.document or any(held is p for p in parts):
                del self._in_place_docs[key]
        self.recovery.settled()
        # the copy a worker kept of it, to rebuild only what changed
        helpers = workers.pool() if workers.ENABLED else None
        key = getattr(entry.document, "remote_key", None)
        if helpers is not None and key:
            helpers.release([key])
        # and what was remembered about its shapes here, which would keep a
        # big import in memory long after its tab had gone
        kernel.forget()
        mesh_core.forget()
        fileio.forget()

        # anything that placed it has to fall back to the file on disk
        for other in dependents:
            library = getattr(other.document, "library", None)
            if library is not None and entry.path:
                library.forget(entry.path)
            # and from now on watches the file: up to date with the tab,
            # it is up to date with the file as it is now; behind it, it
            # is behind, and Local Update says so (GitHub #57)
            if entry.path:
                key = os.path.normcase(os.path.abspath(entry.path))
                seen = other.sources.get(key)
                try:
                    stamp = os.path.getmtime(entry.path)
                except OSError:
                    stamp = None
                current = (seen is not None and seen == entry.published
                           and entry.revision == entry.published
                           and not entry.modified)
                other.sources.pop(key, None)
                if stamp is not None:
                    other.on_disk[key] = stamp if current else -1.0

        if was_active:
            remaining = self.session.documents
            self.activate(remaining[-1] if remaining else None)
        else:
            self.refresh_tabs()
        return True

    def cycle_documents(self, step: int) -> None:
        """Ctrl+Tab through the open documents, the way a browser does."""
        entries = self.session.documents
        if not entries:
            return
        if self.session.active is None or self.on_start_page:
            self.activate(entries[0 if step > 0 else -1])
            return
        index = entries.index(self.session.active)
        self.activate(entries[(index + step) % len(entries)])

    def save_all(self) -> bool:
        """Every document with something to save; back on the one that was
        in front.  False when one was not saved after all."""
        front, saved = self.session.active, True
        for entry in self.session.documents:
            self._look_for_changes(entry.document)
        self._look_at_held()
        # the drawings last: they keep what the files they show hold
        for entry in sorted(self.session.modified(),
                            key=lambda e: e.doc_type == fileformat.DRAWING):
            if not entry.modified:
                continue            # a part of two assemblies, just saved
            if not self.save_document(entry=entry):
                saved = False
                break
        if front is not None and self.session.active is not front:
            self.activate(front)
        return saved

    def close_all(self) -> None:
        for entry in list(self.session.documents):
            if not self.close_entry(entry):
                return

    def close_others(self, key: str) -> None:
        keep = self.session.by_key(key)
        for entry in list(self.session.documents):
            if entry is not keep and not self.close_entry(entry):
                return
        if keep is not None:
            self.activate(keep)

    # ------------------------------------------------------- local update

    def _sync_update_button(self) -> None:
        """Light the Local Update button when what is on screen is behind."""
        entry = self.session.active
        stale = (entry is not None and not entry.is_part
                 and self.session.is_stale(entry))
        self.qat_update.setEnabled(
            stale or bool(entry is not None and entry.maybe))
        names = ", ".join(self._behind_names(entry)) if stale else ""
        maybe = ", ".join(entry.maybe) if entry is not None \
            and entry.doc_type == fileformat.DRAWING and not stale else ""
        self.qat_update.setToolTip(
            "Local Update - bring %s up to date with %s" % (
                entry.label if entry else "this document", names)
            if stale else
            "Local Update - may be out of date: %s" % maybe if maybe else
            "Local Update - nothing has changed in the parts this uses")
        unsaved = self.session.unsaved_models(entry) if entry else []
        self.status_update.setText(
            "Out of date: %s" % names if stale else
            "May be out of date: %s" % maybe if maybe else
            "Not saved, so not in this drawing: %s" % ", ".join(unsaved)
            if unsaved else "")

    def _lost_from(self, entry) -> List[str]:
        """The files a sheet was drawn from that are gone, noted on it."""
        entry.lost = self.drawing_ui.generator.gone(entry.document)
        entry.behind += [n for n in entry.lost if n not in entry.behind]
        return entry.lost

    def _behind_names(self, entry) -> List[str]:
        """The files that changed since this document was built."""
        found = {}
        for name in ([e.label for e in self.session.stale_sources(entry)]
                     + [os.path.basename(p)
                        for p in self.session.changed_on_disk(entry)]
                     + list(entry.behind) + list(entry.maybe)):
            found.setdefault(name.lower(), name)
        return sorted(found.values())

    def _take_part_edits(self, entry) -> List[str]:
        """Let the edits of open parts into one document, and files saved
        since it was built; their names."""
        stale = self.session.stale_sources(entry)
        on_disk = self.session.changed_on_disk(entry)
        library = getattr(entry.document, "library", None)
        if on_disk and library is not None:
            for path in on_disk:
                self._let_go_in_place(path)
                library.forget(path)
                for holder in entry.holders_of(path):
                    library.forget(holder)
        if not stale:
            return self._behind_names(entry)
        names = self._behind_names(entry)
        self.session.publish_all()
        library = getattr(entry.document, "library", None)
        if library is not None:
            for source in stale:
                if source.path:
                    library.forget(source.path)
                    # and the sub-assemblies that hold it, which keep a
                    # body of their own built from the part's old one
                    for holder in entry.holders_of(source.path):
                        library.forget(holder)
        return names

    LINKS_TIP = ("Everything open brought up to date at once: parameters "
                 "linked from other files, and the parts of assemblies and "
                 "drawings")

    def update_links(self) -> None:
        """Every open document reads again what it takes from other files."""
        from ..core import paramlink
        said, trouble = [], []
        self.session.publish_all()
        for entry in self.session:
            d = entry.document
            if entry.doc_type == fileformat.DRAWING \
                    or not hasattr(d, "params"):
                continue
            changed = paramlink.refresh(d)
            if changed:
                said.append("%s: %s" % (entry.label, ", ".join(changed)))
                if entry is not self.session.active:
                    d.rebuild()
            trouble += ["%s, %s" % (entry.label, p)
                        for p in paramlink.problems(d)]
        self.session.publish_all()
        entry = self.session.active
        if entry is not None:
            if entry.is_part:
                if said:
                    self.rebuild(keep_camera=True)
            else:
                keep = self.in_drawing and not self.drawing_ui.may_update()
                names = [] if keep else self._take_part_edits(entry)
                if names:
                    said.append("%s: %s" % (entry.label, ", ".join(names)))
                if (names or said) and not keep:
                    if self.in_drawing:
                        self.drawing_ui.update_views("")
                        self.session.record_sources(entry)
                    else:
                        self.rebuild(keep_camera=True)
        self._sync_update_button()
        self.status_message.setStyleSheet(
            "color: %s;" % C.error if trouble else "")
        self.status_message.setText(
            trouble[0] if trouble else
            "Updated %s." % "; ".join(said) if said
            else "Already up to date.")

    def _on_picked_components(self, what: str) -> None:
        """Alt+V and Alt+T: the picked components shown or hidden, drawn
        see-through or solid, all one way, as the first of them goes."""
        if not self.in_assembly:
            if what == "visible" and self.in_part:
                self._toggle_selected_visibility()
            return
        ui = self.assembly_ui
        ids = ui.selected_occurrences()
        doc = self.assembly
        chosen = [doc.occurrence(i) for i in ids] if doc else []
        chosen = [o for o in chosen if o is not None]
        if not chosen:
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Pick components in the view or the tree first.")
            return
        if what == "visible":
            on = not chosen[0].visible
            for each in chosen:
                each.visible = on
            ui._isolated = None
        else:
            on = not chosen[0].transparent
            for each in chosen:
                each.transparent = on
        doc.modified = True
        ui.show_components()
        ui.browser.refresh()
        self.update_title()

    def local_update(self) -> None:
        """Take the edits made in other tabs into this document.

        Inventor's lightning bolt.  Parts edited in their own tabs do not
        push themselves into every assembly that places them - you say when,
        because rebuilding a large assembly is not free and because a part
        halfway through an edit is not something you want propagating.
        """
        entry = self.session.active
        if entry is None or entry.is_part:
            return
        if self.in_drawing and not self.drawing_ui.may_update():
            return
        names = self._take_part_edits(entry)
        if not names:
            self.status_message.setStyleSheet("")
            self.status_message.setText("Already up to date.")
            return
        if self.in_drawing:
            # the views, not the part behind the window, are what is out
            # of date on a sheet
            self.drawing_ui.update_views(
                "Updated with %s." % ", ".join(names))
            self.session.record_sources(entry)
            self._sync_update_button()
            return
        self.rebuild(keep_camera=True)
        self.status_message.setStyleSheet("")
        self.status_message.setText("Updated with %s." % ", ".join(names))

    def _model_corners(self) -> list:
        """The eight corners of what is on show, the part or the whole
        assembly, in the model's coordinates; [] when there is nothing."""
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        box = Bnd_Box()
        shapes = []
        if self.in_assembly and self.assembly is not None:
            for occurrence in self.assembly.occurrences:
                if occurrence.suppressed or not occurrence.visible:
                    continue
                try:
                    placed = occurrence.placed()
                except Exception:
                    placed = None
                if placed is not None and not placed.IsNull():
                    shapes.append(placed)
        elif self.document is not None and self.document.shape is not None:
            shapes.append(self.document.shape)
        for shape in shapes:
            try:
                BRepBndLib.Add_s(shape, box, True)
            except Exception:
                pass
        if box.IsVoid():
            return []
        x0, y0, z0, x1, y1, z1 = box.Get()
        return [(x, y, z) for x in (x0, x1) for y in (y0, y1)
                for z in (z0, z1)]

    def _thumbnail_crop(self, image) -> "QtCore.QRect":
        """The square of the view a thumbnail is cut from: round the model,
        with a margin, wherever it has been panned or zoomed to, so the
        picture Explorer shows is the model and not a corner of the window
        it was saved from.  The middle of the view when that fails."""
        w, h = image.width(), image.height()
        side = min(w, h)
        middle = QtCore.QRect((w - side) // 2, (h - side) // 2, side, side)
        corners = self._model_corners()
        vp = self.viewport
        if not corners or vp.width() <= 0 or vp.height() <= 0:
            return middle
        sx, sy = w / float(vp.width()), h / float(vp.height())
        try:
            points = [vp.project(c) for c in corners]
        except Exception:
            return middle
        xs = [p[0] * sx for p in points]
        ys = [p[1] * sy for p in points]
        left, right = max(0.0, min(xs)), min(float(w), max(xs))
        top, bottom = max(0.0, min(ys)), min(float(h), max(ys))
        if right - left < 8 or bottom - top < 8:
            return middle               # off screen, or too small to frame
        span = max(right - left, bottom - top) * 1.12
        span = max(span, 64.0)
        cx, cy = (left + right) / 2.0, (top + bottom) / 2.0
        if span <= side:
            x = min(max(cx - span / 2.0, 0.0), w - span)
            y = min(max(cy - span / 2.0, 0.0), h - span)
        else:
            # wider than the view is tall: the square reaches past the
            # view, and _square_crop fills the strip it has no picture for
            x, y = cx - span / 2.0, cy - span / 2.0
        return QtCore.QRect(int(round(x)), int(round(y)), int(span),
                            int(span))

    @staticmethod
    def _square_crop(image, rect) -> "QtGui.QImage":
        """``rect`` of the view's picture, any part of it past the edges
        filled with the view's own background, top to bottom."""
        inside = rect.intersected(image.rect())
        if inside == rect:
            return image.copy(rect)
        out = QtGui.QImage(rect.size(), QtGui.QImage.Format_ARGB32)
        x = min(max(inside.left(), 0), image.width() - 1)
        top = image.pixelColor(x, 0)
        bottom = image.pixelColor(x, image.height() - 1)
        painter = QtGui.QPainter(out)
        fade = QtGui.QLinearGradient(0, -rect.top(), 0,
                                     image.height() - rect.top())
        fade.setColorAt(0.0, top)
        fade.setColorAt(1.0, bottom)
        painter.fillRect(out.rect(), QtGui.QBrush(fade))
        painter.drawImage(inside.topLeft() - rect.topLeft(), image, inside)
        painter.end()
        return out

    def _thumbnail(self) -> Optional[bytes]:
        """Render the viewport to a 256x256 PNG for the archive."""
        import tempfile

        # a drawing's picture is its sheet, not the 3D view behind it
        if self.in_drawing:
            return self.drawing_ui.thumbnail()
        if not self.viewport._ready:
            return None
        handle, temporary = tempfile.mkstemp(suffix=".png")
        os.close(handle)
        try:
            if not self.viewport.grab_image(temporary, clean=True):
                return None
            image = QtGui.QImage(temporary)
            if image.isNull():
                return None
            square = self._square_crop(image, self._thumbnail_crop(image))
            preview = square.scaled(
                fileformat.THUMBNAIL_SIZE, fileformat.THUMBNAIL_SIZE,
                QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
            buffer = QtCore.QBuffer()
            buffer.open(QtCore.QIODevice.WriteOnly)
            preview.save(buffer, "PNG")
            return bytes(buffer.data())
        except Exception:
            return None
        finally:
            try:
                os.remove(temporary)
            except OSError:
                pass

    def import_geometry(self) -> None:
        if self.in_cam:
            self.cam_ui.add_part()
            return
        if self.in_assembly:
            self.assembly_ui.place_component()
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import Geometry", self.project_folder(),
            fileio.import_filter())
        if not path:
            return
        from ..core import plugins as _plugins
        if _plugins.format_for(path) is not None:
            # another system's part or assembly: written out as InventCraft
            # documents, and opened beside this one
            self.open_plugin_format(path)
            return
        from ..core import meshimport
        if meshimport.is_mesh(path):
            self.import_mesh(path)
            return
        placements, solids = stepimport.survey(path)
        if placements or solids > 1:
            answer = QtWidgets.QMessageBox.question(
                self, "Import",
                "%s is %s.\n\nOpen it as an assembly instead? Every part "
                "becomes its own InventCraft part, placed where it was, with its "
                "name and colour, and a part used many times is stored "
                "once. Large models stay quick that way.\n\n"
                "Yes opens it as an assembly. No brings the whole thing "
                "into this part as a single body."
                % (os.path.basename(path), self._describe_foreign(
                    placements, solids)),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
                | QtWidgets.QMessageBox.Cancel, QtWidgets.QMessageBox.Yes)
            if answer == QtWidgets.QMessageBox.Cancel:
                return
            if answer == QtWidgets.QMessageBox.Yes:
                self.import_as_assembly(path)
                return
        simplify = False
        if placements or solids > 1:
            # a vendor's motor or connector, brought in as one body: most
            # of what is in it is hidden inside and only slows the part
            simplify = QtWidgets.QMessageBox.question(
                self, "Import",
                "Keep only the outside of it? Parts hidden inside others "
                "and inner cavities are left out: lighter and quicker, and "
                "the same to design round.",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.Yes) == QtWidgets.QMessageBox.Yes
        up_from = ""
        maker = stepimport.made_y_up(path)
        project_up = "Z"
        try:
            project_up = self.start_page.projects.active().up
        except Exception:
            pass
        if maker and project_up == "Z":
            # its Y up was the maker's up: stand it on this part's floor
            if QtWidgets.QMessageBox.question(
                    self, "Import",
                    "%s came from %s, where Y is up. Stand it up the way "
                    "this part is, with its Y along Z?"
                    % (os.path.basename(path), maker),
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                    QtWidgets.QMessageBox.Yes) == QtWidgets.QMessageBox.Yes:
                up_from = "Y"
        self.document.push_undo()
        feature = ImportFeature()
        feature.simplify = simplify
        feature.up_from = up_from
        feature.path = path
        feature.name = os.path.splitext(os.path.basename(path))[0]
        feature.operation = "new" if self.document.shape is None else "join"
        self.document.add_feature(feature)
        report = self.rebuild(keep_camera=False)
        if not report.ok:
            QtWidgets.QMessageBox.warning(self, "Import", report.message)
            return
        self._check_import_size(feature)
        if not up_from and not simplify:
            said = self._adopt_annotations(path)
            if said:
                self.status_message.setText("Imported, with %s." % said)

    def _adopt_annotations(self, path: str) -> str:
        """The sizes, datums and tolerances of a STEP file just brought in,
        put on the part; in words, "" for none."""
        from ..core import stepgdt
        try:
            report = stepgdt.adopt(self.document, path)
        except Exception:                               # noqa: BLE001
            return ""
        if report.carried:
            self._draw_visible_sketches()
            self.viewport.redraw()
            self._refresh_trees()
        return report.line()

    def import_mesh(self, path: str) -> Optional[ImportFeature]:
        """An STL, OBJ or 3MF into the part: how many triangles to keep, as
        a solid or a mesh only, and its unit, asked first."""
        from . import mesh_import_ui
        asked = mesh_import_ui.ask(self, path)
        if asked is None:
            return None
        target, mesh_only, scale = asked
        self.document.push_undo()
        feature = ImportFeature()
        feature.path = path
        feature.name = os.path.splitext(os.path.basename(path))[0]
        feature.mesh_target = int(target)
        feature.mesh_only = bool(mesh_only)
        feature.scale = float(scale)
        feature.operation = "new" if self.document.shape is None else "join"
        if mesh_only:
            # a mesh cannot be joined to anything: a body of its own
            feature.operation = "new"
        self.status_message.setStyleSheet("")
        self.status_message.setText("Building %s..." % feature.name)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.document.add_feature(feature)
            report = self.rebuild(keep_camera=False)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if not report.ok:
            QtWidgets.QMessageBox.warning(self, "Import", report.message)
            return feature
        self._check_import_size(feature)
        return feature

    def _check_import_size(self, feature) -> None:
        """A model a few hundredths of a millimetre across was drawn in
        metres and read as millimetres: offer it a thousand times bigger."""
        from ..core import kernel
        shape = self.document.shape
        if shape is None:
            return
        try:
            box = kernel.bounding_box(shape)
        except Exception:
            return
        largest = max(box[3] - box[0], box[4] - box[1], box[5] - box[2])
        if not 0 < largest < 2.0:
            return
        if QtWidgets.QMessageBox.question(
                self, "Import",
                "It is only %.3g mm across. Was it drawn in metres? Make it "
                "1000 times bigger, %.4g mm across?" % (largest,
                                                        largest * 1000),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.Yes) == QtWidgets.QMessageBox.Yes:
            feature.scale = 1000.0
            self.rebuild(keep_camera=False)

    @staticmethod
    def _describe_foreign(placements: int, solids: int) -> str:
        if placements:
            return "an assembly, with %d placements in it" % placements
        return "one part with %d separate bodies" % solids

    def open_foreign(self, path: str) -> bool:
        """A file from another CAD system, opened the way Inventor would.

        With parts in it, as an assembly of them. Otherwise as a new part
        holding its one body, which is what opening a single solid means.
        """
        placements, solids = stepimport.survey(path)
        if placements or solids > 1:
            folder = self._import_folder(path)
            answer = QtWidgets.QMessageBox.question(
                self, "Open %s" % os.path.basename(path),
                "%s is %s.\n\nInventCraft opens it as an assembly: every part "
                "its own InventCraft part, placed where it was, sub-assemblies, "
                "names and colours kept, into a new folder:\n\n    %s\n\n"
                "No opens it as a single part instead, everything in one "
                "body."
                % (os.path.basename(path),
                   self._describe_foreign(placements, solids), folder),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
                | QtWidgets.QMessageBox.Cancel, QtWidgets.QMessageBox.Yes)
            if answer == QtWidgets.QMessageBox.Cancel:
                return False
            if answer == QtWidgets.QMessageBox.Yes:
                return self.import_as_assembly(path, folder)
        self.new_document(prompt=False)
        feature = ImportFeature()
        feature.path = path
        feature.name = stepimport._stem(path)
        feature.operation = "new"
        self.document.add_feature(feature)
        report = self.rebuild(keep_camera=False)
        if not report.ok:
            QtWidgets.QMessageBox.warning(self, "Open", report.message)
        said = self._adopt_annotations(path) if report.ok else ""
        self.status_message.setText(
            "Opened %s as a part%s. Save it to keep it."
            % (os.path.basename(path), ", with " + said if said else ""))
        return True

    def open_plugin_format(self, path: str) -> bool:
        """A file a plugin reads (an Inventor part, say): written out as
        InventCraft documents in a new folder, the top one opened, and
        what could not come across said."""
        from ..core import plugins as _plugins
        fmt = _plugins.format_for(path)
        folder = self._import_folder(path)
        progress = QtWidgets.QProgressDialog(
            "Reading %s" % os.path.basename(path), "", 0, 0, self)
        progress.setWindowTitle("Opening %s" % os.path.basename(path))
        progress.setCancelButton(None)
        progress.setWindowModality(QtCore.Qt.WindowModal)
        progress.setMinimumDuration(400)

        def report(text: str, done: int, total: int) -> None:
            progress.setLabelText("%s  %d of %d" % (text, done, total)
                                  if total else text)
            progress.setMaximum(total)
            progress.setValue(done)
            QtWidgets.QApplication.processEvents()

        def confirm(question: str) -> bool:
            progress.hide()
            answer = QtWidgets.QMessageBox.question(
                self, fmt.title, question,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.Yes) == QtWidgets.QMessageBox.Yes
            progress.show()
            return answer

        def ask(title, fields, given):
            from . import plugins_ui
            progress.hide()
            try:
                return plugins_ui.ask_fields(self, title, fields, given)
            finally:
                progress.show()

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            done = _plugins.open_foreign(path, folder, progress=report,
                                         confirm=confirm, ask=ask)
        except Exception as exc:
            QtWidgets.QApplication.restoreOverrideCursor()
            progress.close()
            QtWidgets.QMessageBox.critical(
                self, "Open failed", "%s could not be opened:\n\n%s"
                % (os.path.basename(path), exc))
            return False
        QtWidgets.QApplication.restoreOverrideCursor()
        progress.close()
        if not self.open_path(done["path"]):
            return False
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Opened %s with %s, saved as InventCraft files in %s"
            % (os.path.basename(path), fmt.panel or fmt.title, folder))
        if done["notes"]:
            self._show_import_report(path, done["notes"])
        return True

    def _show_import_report(self, path: str, notes) -> None:
        box = QtWidgets.QMessageBox(self)
        box.setIcon(QtWidgets.QMessageBox.Information)
        box.setWindowTitle("Import report")
        box.setText("%s is open. What did not come across as it was:"
                    % os.path.basename(path))
        box.setDetailedText("\n".join(notes))
        lines = list(notes[:8])
        if len(notes) > 8:
            lines.append("... and %d more (Show Details)" % (len(notes) - 8))
        box.setInformativeText("\n".join(lines))
        box.exec()

    def _import_folder(self, path: str) -> str:
        """A new folder for the parts an import makes: the project's, or
        beside the file."""
        project = self.project_folder()
        if project and os.path.isdir(project):
            base = os.path.join(project, stepimport._stem(path))
            folder, n = base, 2
            while os.path.exists(folder):
                folder = "%s (%d)" % (base, n)
                n += 1
            return folder
        return stepimport.default_folder(path)

    def import_as_assembly(self, path: str,
                           folder: Optional[str] = None) -> bool:
        """Write a foreign file out as InventCraft parts and assemblies, and open it."""
        folder = folder or self._import_folder(path)
        progress = QtWidgets.QProgressDialog(
            "Reading %s" % os.path.basename(path), "", 0, 0, self)
        progress.setWindowTitle("Opening as an assembly")
        progress.setCancelButton(None)
        progress.setWindowModality(QtCore.Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.show()
        QtWidgets.QApplication.processEvents()

        def report(message: str, done: int, total: int) -> None:
            progress.setLabelText(
                "%s  %d of %d" % (message, done, total) if total else message)
            progress.setMaximum(total)
            progress.setValue(done)
            QtWidgets.QApplication.processEvents()

        try:
            top = self._import_elsewhere(path, folder, report)
            if top is None:
                top = stepimport.import_assembly(path, folder, report)
        except Exception as exc:
            progress.close()
            QtWidgets.QMessageBox.critical(
                self, "Open failed",
                "%s could not be opened as an assembly:\n\n%s"
                % (os.path.basename(path), exc))
            return False
        progress.close()
        if not self.open_path(top):
            return False
        parts = len([n for n in os.listdir(os.path.join(folder, "Parts"))
                     if n.lower().endswith(fileformat.extension_for(
                         fileformat.PART))])
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Opened %s as an assembly of %d parts, saved in %s%s"
            % (os.path.basename(path), parts, folder, "".join(
                ". Left out: %s" % one for one in stepimport.LEFT_OUT.get(
                    os.path.abspath(path), []))))
        return True

    def _import_elsewhere(self, path: str, folder: str, report):
        """Read and write out a foreign assembly in a worker, the window live.

        Reading the file is most of it, and one core's work: done here it
        froze the window, progress dialog and all, for six seconds on a
        15 MB export. A worker reads it and writes the parts out, telling
        the window how far it has got through a file; then every worker
        meshes the parts, biggest first. None if no worker could, and it is
        done here as before.
        """
        helpers = workers.pool()
        if helpers is None:
            return None
        import tempfile
        import uuid
        note = os.path.join(tempfile.gettempdir(),
                            "inventcraft-import-%s.json" % uuid.uuid4().hex)
        poll = QtCore.QTimer(self)
        poll.setInterval(100)

        def look() -> None:
            try:
                with open(note, encoding="utf-8") as handle:
                    state = json.load(handle)
            except (OSError, ValueError):
                return
            report(state.get("message", ""), int(state.get("done", 0)),
                   int(state.get("total", 0)))

        poll.timeout.connect(look)
        poll.start()
        try:
            answer = self._wait_responsive(helpers.submit(
                "import_assembly", path=os.path.abspath(path),
                folder=os.path.abspath(folder), progress=note),
                "Opening...")
        except Exception:
            return None
        finally:
            poll.stop()
            for leftover in (note, note + ".new"):
                try:
                    os.remove(leftover)
                except OSError:
                    pass
        stepimport.LEFT_OUT[os.path.abspath(path)] = list(
            answer.get("left_out") or [])
        top = answer.get("top")
        if not top or not os.path.exists(top):
            return None
        # every part is new, so none is looked up first, and they go out
        # heaviest first as workers come free
        parts = list(answer.get("parts") or [])
        report("Meshing %d parts" % len(parts), 0, len(parts))
        trusted = sorted(core_rules.trusted_paths())
        helpers.map("build", [{"path": p, "trusted": trusted} for p in parts],
                    wait=lambda f: self._wait_responsive(f, "Opening..."),
                    each=lambda done, total: report("Meshing parts",
                                                    done, total))
        return top

    def export_geometry(self) -> None:
        if self.in_cam:
            # a sheet's deliverable is its toolpath, not a solid
            self.cam_ui.export_dxf()
            return
        if self.in_drawing:
            # a drawing goes out as what it is: PDF, DXF, SVG or a picture
            self.drawing_ui.export_as("pdf", "Export")
            return
        document = self.active_document
        if document.shape is None:
            QtWidgets.QMessageBox.information(self, "Export",
                                              "There is no body to export.")
            return
        from .export_dialog import ASSEMBLY_FORMATS, SHAPE_FORMATS, \
            ExportFileDialog, write_shape
        formats = SHAPE_FORMATS
        if self.in_assembly:
            # an assembly can also go out as a robot, for ROS and Gazebo
            formats = ASSEMBLY_FORMATS + (("urdf", "URDF robot (*.urdf)"),)
        dialog = ExportFileDialog(
            self, "Export", self.in_project(document.title + ".step"),
            formats, default="step", frames=self._ucs_frames())
        path, kind, options = dialog.run()
        if not path:
            return
        try:
            if kind == "urdf" or path.lower().endswith(".urdf"):
                from ..core import urdf
                done = urdf.export(document, path)
                self.status_message.setText(
                    "Exported %s: %d links, meshes in the meshes folder "
                    "beside it" % (os.path.basename(path), done["links"]))
                return
            write_shape(document.shape, path, kind, options, document)
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QMessageBox.critical(self, "Export failed", str(exc))
            return
        self.status_message.setText("Exported %s%s" % (
            os.path.basename(path),
            ", with " + options.said if options.said else ""))

    def _ucs_frames(self) -> list:
        """The part's coordinate systems, for a file to be written in."""
        systems = getattr(self.active_document, "coordinate_systems", None)
        return list(systems()) if systems is not None else []

    def _confirm_discard(self) -> bool:
        """Offer to save every modified document. False means "stop"."""
        if not self._out_of_sketch():
            return False
        entries = list(self.session.documents)
        for i, entry in enumerate(entries):
            # a part held by two of them is asked about once, with the last
            if not self._ask_to_save(entry, self._unsaved_parts(
                    entry, entries[i + 1:])):
                return False
        # edited in place, and its component taken out of the assembly since
        inside = [part for entry in entries for part in entry.unsaved_parts]
        for document in self.session.unsaved_in_place().values():
            if any(document is part for part in inside):
                continue
            answer = self._save_question(os.path.basename(document.path))
            if answer == QtWidgets.QMessageBox.Cancel:
                return False
            if answer == QtWidgets.QMessageBox.Save:
                self._save_components([document])
                if document.modified:
                    return False
        return True

    def _save_question(self, names: str):
        return QtWidgets.QMessageBox.question(
            self, APP_NAME, "Save changes to %s?" % names,
            QtWidgets.QMessageBox.Save | QtWidgets.QMessageBox.Discard
            | QtWidgets.QMessageBox.Cancel)

    def _unsaved_parts(self, entry, others) -> list:
        """The parts edited in place in an assembly and not saved, but for
        those that one of the ``others`` holds as well."""
        self._look_at_held()
        held = [part for other in others for part in other.unsaved_parts]
        return [part for part in entry.unsaved_parts
                if not any(part is other for other in held)]

    def _ask_to_save(self, entry, parts) -> bool:
        """Offer to save a document and the parts edited in place in it,
        all in one question.  False means "stop"."""
        own = self._look_for_changes(entry.document)
        if not own and not parts:
            return True
        self.activate(entry)
        answer = self._save_question(", ".join(
            ([entry.label] if own else [])
            + [os.path.basename(part.path) for part in parts]))
        if answer == QtWidgets.QMessageBox.Cancel:
            return False
        if answer == QtWidgets.QMessageBox.Save:
            if own:
                if not self.save_document(entry=entry):
                    return False
            else:
                self._save_components(parts)
                self._update_title()
                self.refresh_tabs()
                self.recovery.settled()
            # one that could not be written, or was not to be written over
            return not any(part.modified for part in parts)
        return True

    def _look_for_changes(self, document) -> bool:
        """Whether a document has something to save, also where the command
        that changed it did not say so.  What a window or a sketch still
        open is trying out is no change yet."""
        if document is self.active_document and self._trying_out():
            return bool(getattr(document, "modified", False))
        return unsaved.look(document)

    def _trying_out(self) -> bool:
        """Whether a window or a sketch is open that changes the document
        while it is filled in."""
        return (self.editor.active or self._active_dialog is not None
                or self.assembly_ui.dialog is not None
                or self.cam_ui.dialog is not None
                or QtWidgets.QApplication.activeModalWidget() is not None)

    def _keep_star_right(self) -> None:
        """The star for a command that marked its document and did not have
        the title written again: a symbol turned on a drawing, a rule taken
        out.  It only came with the next command that did."""
        entry = self.session.active
        if entry is None or self._trying_out():
            return
        # asked three times a second, so only what stands in memory: which
        # parts an assembly holds is asked of its files, hundreds of them,
        # and those may be on a slow drive.  What the title says is part of
        # it: a save takes the star off between two looks
        now = (entry.key, bool(getattr(entry.document, "modified", False)),
               frozenset(self.session.unsaved_in_place()),
               self.windowTitle())
        if now == getattr(self, "_star_for", None):
            return
        if entry.modified != self.windowTitle().endswith(" *"):
            self._update_title()
        self._star_for = now[:3] + (self.windowTitle(),)

    def _look_at_held(self) -> None:
        """The same for the parts held from an edit in place: a change that
        could not be looked at while it was made is seen now."""
        for document in list(self._in_place_docs.values()):
            self._look_for_changes(document)

    def _update_title(self) -> None:
        document = self.drawing if self.in_drawing else self.active_document
        entry = self.session.active
        self._look_for_changes(document)
        self._look_at_held()
        # with what was edited in place in an assembly: it is saved with it
        mark = " *" if document.modified \
            or entry is not None and entry.modified else ""
        name = entry.label if entry is not None else document.title
        self.setWindowTitle("%s  -  %s%s" % (APP_NAME, name, mark))
        self.ribbon.set_document_label("%s%s" % (name, mark))
        # in a sketch the arrows step through the sketch's own history,
        # so that is what they show: the part's left Redo greyed out while
        # the sketch had plenty to redo
        history = self.editor if self.editor.active else document
        self.qat_undo.setEnabled(bool(getattr(history, "can_undo", False)))
        self.qat_redo.setEnabled(bool(getattr(history, "can_redo", False)))
        if entry is not None:
            self.doc_tabs.setTabText(
                self.doc_tabs.currentIndex(), "%s%s" % (entry.label, mark))
        self._sync_update_button()
        self._sync_units()

    # the assembly controller lives outside this class, so it needs a name
    # that does not start with an underscore
    update_title = _update_title

    # =============================================================== rebuild

    def rebuild(self, keep_camera: bool = True):
        """The document built again and everything it shows drawn: the
        model, planes, sketches, threads, decals, highlights, each asking
        the view to draw, all in one frame at the end.  Drawn after each
        of them, a 200 tooth sprocket's preview drew the view seven times
        over."""
        viewport = getattr(self, "viewport", None)
        if viewport is None or not hasattr(viewport, "one_frame"):
            return self._rebuild(keep_camera)
        with viewport.one_frame():
            return self._rebuild(keep_camera)

    def _rebuild(self, keep_camera: bool = True):
        # A failed unfold already returned to the folded view. Its message
        # belongs to that attempt, unless another command spoke since.
        if self._flat_failure:
            if self.status_message.text() == self._flat_failure:
                self.status_message.setStyleSheet("")
                self.status_message.setText("")
            self._flat_failure = ""
        if self.in_cam or self.in_assembly:
            self.viewport.show_images("visible", [])
        if self.in_cam:
            report = self.cam_ui.rebuild(keep_camera)
            self._after_rebuild()
            return report
        if self.in_assembly:
            report = self.assembly_ui.rebuild(keep_camera)
            self._after_rebuild()
            return report
        report = self.document.rebuild()
        self.run_rules()
        # the origin planes step aside as soon as the part has a body
        self.document.autohide_origin_planes()
        # A part whose contents actually changed leaves anything placing it
        # behind.  Those documents are told, not updated.  This comes after
        # the auto-hide, which writes to the document too: reading the
        # signature before it would see a change on the *next* rebuild that
        # nobody made.
        entry = self.session.by_document(self.document)
        if entry is not None:
            entry.note_change()
        # a change that took no undo step of its own gets one here; not
        # while a feature dialog is open (its preview changes are one step,
        # pushed when it opened) nor while sketching (the sketch keeps its
        # own steps, handed over at Finish Sketch)
        if getattr(self, "_active_dialog", None) is None \
                and not self.editor.active:
            self.document.note_change()
        # a box drag selects in a part as it does in an assembly, and it
        # is always drawn, even where it takes nothing
        self.viewport.box_select_enabled = True
        # with a feature dialog open, the part as it was and what the
        # feature does to it; otherwise the part
        if getattr(self, "flat_mode", False):
            self._show_flat(keep_camera)
        elif not self._feature_preview(keep_camera):
            self.viewport.set_shape(
                self.document.shown_shape(), keep_camera=keep_camera,
                appearance=self.document.material_appearance)
        self._draw_visible_planes()
        self._draw_visible_sketches()
        self._draw_threads()
        self._draw_decals()
        self._refresh_trees()
        self.properties.update_from(self.document)
        self._update_title()

        self.status_build.setText(report.message)
        if report.errors:
            self.status_build.setStyleSheet("color: %s;" % C.error)
        elif report.warnings:
            self.status_build.setStyleSheet("color: %s;" % C.warn)
        else:
            self.status_build.setStyleSheet("color: %s;" % C.text_dim)
        self._after_rebuild()
        return report

    def _after_rebuild(self) -> None:
        """Note what an assembly or sheet was built against, and re-check."""
        entry = self.session.active
        if entry is not None and entry.doc_type == fileformat.DRAWING:
            # nothing was drawn on the sheet here: what its views have not
            # seen yet they still have not
            self.session.record_new_sources(entry)
        elif entry is not None and not entry.is_part:
            self.session.record_sources(entry)
        self._sync_update_button()
        self.run_rules()
        self.draw_cog()
        self._simulations_changed()
        if self.measure_dialog is not None:
            self.measure_dialog.model_changed()

    # -- View, Centre of Gravity ------------------------------------------------

    def set_show_cog(self, on: bool) -> None:
        from ..core import prefs as user_prefs
        p = user_prefs.prefs()
        if bool(p.show_cog) != bool(on):
            p.show_cog = bool(on)
            try:
                p.save()
            except OSError:
                pass
        self.draw_cog()

    def cog(self):
        """Where the centre of gravity of what is on screen is, or None."""
        try:
            if self.in_assembly and self.assembly is not None:
                from ..core import asmcheck
                mass, at = asmcheck.centre_of_gravity(self.assembly)
                return tuple(float(c) for c in at) if mass > 0 else None
            if self.in_part and self.document.shape is not None:
                _v, at = kernel.volume_and_centre(self.document.shape)
                return tuple(float(c) for c in at)
        except Exception:                               # noqa: BLE001
            return None
        return None

    def draw_cog(self) -> None:
        """The centre of gravity's mark: a point, three short axes and CG,
        drawn over the model while the View switch is on."""
        vp = getattr(self, "viewport", None)
        if vp is None:
            return
        old = getattr(self, "_cog_drawn", None)
        if old:
            vp.remove_drawn(old)
        self._cog_drawn = []
        btn = getattr(self, "cog_btn", None)
        if btn is None or not btn.isChecked():
            vp.redraw()
            return
        at = self.cog()
        if at is None:
            vp.redraw()
            return
        size = max(1.0, vp.view_span() * 0.04)
        with vp.collecting() as drawn:
            vp.draw_point(at, C.annotation, 9.0)
            for axis, colour in (((1, 0, 0), "#e5484d"),
                                 ((0, 1, 0), "#46a758"),
                                 ((0, 0, 1), "#3e83f8")):
                for sign in (1, -1):
                    vp.draw_edge(at, tuple(at[k] + axis[k] * size * sign
                                           for k in range(3)), colour,
                                 width=2.2)
            vp.draw_text("CG", tuple(at[k] + size * 0.6 for k in range(3)),
                         C.annotation, 14.0)
        self._cog_drawn = list(drawn)
        vp.over_all(self._cog_drawn)
        vp.redraw()

    def pick_shape(self):
        """The shape currently on screen - what the user is clicking on.

        While a feature previews, that is the part as it was before it: a
        fillet's edges are picked on the sharp body, so a picked edge can
        be clicked again to drop it.
        """
        base = getattr(self, "_preview_base", None)
        return base if base is not None else self.document.everything

    def _refresh_trees(self) -> None:
        """The part's tree, and while it is edited in place the assembly's
        tree it is shown in: that is the one on screen, and a feature made
        or renamed inside the part did not show there until the tree was
        switched to Assembly and back."""
        self.browser.refresh()
        if self.in_place and self.in_part:
            self.assembly_ui.browser.refresh()

    def _in_place_plane(self, what: str, key: str) -> None:
        """An origin plane of the part edited in place, from the tree."""
        if not (self.in_place and self.in_part):
            return
        if what == "visible":
            self.toggle_plane_visibility(key)
            self.assembly_ui.browser.refresh()
        elif what == "sketch":
            self.start_sketch_on_plane(key)

    def _in_place_rollback(self, index: int) -> None:
        if not (self.in_place and self.in_part):
            return
        self.set_rollback(None if index < 0 else index)
        self.assembly_ui.browser.refresh()

    def toggle_plane_visibility(self, name: str) -> None:
        self.document.set_plane_visible(name,
                                        not self.document.plane_visible(name))
        self._draw_visible_planes()
        self._refresh_trees()
        self._update_title()

    def set_planes_visibility(self, names, visible: bool) -> None:
        """Show or hide several origin/work planes together in one refresh."""
        if not names:
            return
        for name in names:
            self.document.set_plane_visible(name, bool(visible))
        self._draw_visible_planes()
        self._refresh_trees()
        self._update_title()

    def _toggle_selected_visibility(self) -> None:
        """Alt+V in a part: toggle visibility of every plane, sketch, or body
        selected in the model tree, all one way as the first selected goes."""
        from .browser import ROLE_ID, ROLE_KIND
        planes = self.browser.selected_plane_names()
        sketches = []
        bodies = []
        for item in self.browser.selectedItems():
            kind = item.data(0, ROLE_KIND)
            if kind == "feature":
                fid = int(item.data(0, ROLE_ID))
                feat = self.document.feature(fid)
                if isinstance(feat, SketchFeature) and fid not in sketches:
                    sketches.append(fid)
            elif kind == "body":
                name = str(item.data(0, ROLE_ID))
                if name not in bodies:
                    bodies.append(name)
        if not planes and not sketches and not bodies:
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Select planes, sketches, or bodies in the tree first.")
            return
        if planes:
            target = not self.document.plane_visible(planes[0])
            self.set_planes_visibility(planes, target)
        if sketches:
            want_hidden = not self.browser.is_sketch_hidden(sketches[0])
            for fid in sketches:
                if self.browser.is_sketch_hidden(fid) != want_hidden:
                    self.browser.toggle_sketch_visibility(fid)
        if bodies:
            action = "hide" if self.document.body_visible(bodies[0]) else "show"
            for name in bodies:
                self.set_body_visibility(action, name)

    # the colours of what a feature does: green it adds, red it takes away
    PREVIEW_ADD = "#4ee08a"
    PREVIEW_CUT = "#e05a5a"
    PREVIEW_INTERSECT = "#e0a355"
    # past this many faces in a body the differences are not worked out,
    # and the feature's result is shown as it is
    PREVIEW_FACE_LIMIT = 2500

    def _feature_preview(self, keep_camera: bool = True) -> bool:
        """While a feature dialog is open, show what it will do.

        The part as it was before the feature, and over it, see-through,
        what the feature changes: green what it adds, red what it takes
        away.  A feature that sweeps out a tool, an extrude, a revolve, a
        hole, shows the whole tool, so a cut shows how far it reaches; a
        fillet, a chamfer, a pattern or a mirror shows the material it
        adds and removes.  Nothing to tell apart, and the result is shown
        as it is: False, and the caller draws the part as usual.
        """
        vp = self.viewport
        vp.remove_drawn(getattr(self, "_preview_drawn", []))
        self._preview_drawn = []
        self._preview_base = None
        dialog = self._active_dialog
        feature = getattr(dialog, "feature", None)
        if (dialog is None or feature is None or self.in_assembly
                or self.in_cam or getattr(dialog, "_closed", True)
                or getattr(dialog, "shows_result", False)
                or feature.suppressed):
            return False
        own = getattr(dialog, "own_preview", None)
        shown = own() if own is not None else None
        if shown is not None:
            self._show_preview(feature, *shown, keep_camera)
            return True
        if feature.error:
            return False
        try:
            parts = self.document.preview_parts(feature.id)
        except Exception:
            parts = None
        if not parts:
            return False
        from ..core.features import CUT, INTERSECT
        hidden = getattr(self.document, "hidden_bodies", set())
        before = [(n, s) for n, s in parts["before"] if n not in hidden]
        after = [(n, s) for n, s in parts["after"] if n not in hidden]
        quilts = [s for n, s in parts.get("quilts_before") or []
                  if n not in hidden]
        # a surface it makes or changes, over the ones there were
        fresh = [s for _n, s in parts.get("quilts_after") or []
                 if not any(s.IsSame(q) for q in quilts)]
        ghosts = []
        tool = parts.get("tool")
        if tool is not None and tool[0] is not None:
            shape, op = tool
            colour = (self.PREVIEW_CUT if op == CUT else
                      self.PREVIEW_INTERSECT if op == INTERSECT
                      else self.PREVIEW_ADD)
            ghosts.append((shape, colour))
        else:
            ghosts = self._preview_differences(before, after)
            if ghosts is None:
                return False
            ghosts = list(ghosts) + [(s, self.PREVIEW_ADD) for s in fresh]
        if not ghosts:
            return False
        there = [s for _n, s in before] + quilts
        base = (kernel.compound(there) if len(there) > 1
                else there[0] if there else None)
        self._show_preview(feature, base, ghosts, keep_camera)
        return True

    def _show_preview(self, feature, base, ghosts, keep_camera: bool
                      ) -> None:
        """``base`` as the part on screen, to be picked on, and the
        ``ghosts``, (shape, colour) and how see-through where it matters,
        over it."""
        vp = self.viewport
        self._preview_base = base
        vp.set_shape(base, keep_camera=keep_camera,
                     appearance=self.document.material_appearance)
        with vp.collecting() as drawn:
            for ghost in ghosts:
                vp.draw_ghost(*ghost)
            self._preview_picks(feature, base)
        self._preview_drawn = drawn
        vp.redraw()

    def _preview_differences(self, before, after):
        """What changed between two sets of bodies: (shape, colour) pairs.

        None when it cannot be worked out cheaply enough to be worth it.
        """
        was = dict(before)
        now = dict(after)
        out = []
        for name, shape in now.items():
            old = was.get(name)
            if old is None:
                out.append((shape, self.PREVIEW_ADD))
                continue
            if old.IsSame(shape):
                continue
            if (len(kernel.faces(old)) > self.PREVIEW_FACE_LIMIT
                    or len(kernel.faces(shape)) > self.PREVIEW_FACE_LIMIT):
                return None
            for left, right, colour in ((shape, old, self.PREVIEW_ADD),
                                        (old, shape, self.PREVIEW_CUT)):
                try:
                    piece = kernel.boolean(left, right, "cut")
                except Exception:
                    # nothing left over: a fillet on an outside corner
                    # only takes material, and adds none
                    continue
                if piece is not None and kernel.is_valid(piece) \
                        and kernel.faces(piece):
                    try:
                        if kernel.volume(piece) < 1e-9:
                            continue
                    except Exception:
                        pass
                    out.append((piece, colour))
        for name, shape in was.items():
            if name not in now:
                out.append((shape, self.PREVIEW_CUT))
        return out

    def _preview_picks(self, feature, base) -> None:
        """The edges or faces a feature works on, picked out on the base."""
        refs = next((r for r in (getattr(feature, k, None) for k in
                                 ("refs", "edges", "faces"))
                     if r is not None and hasattr(r, "resolve_all")), None)
        if base is None or refs is None or not len(refs):
            return
        try:
            found, _lost = refs.resolve_all(base)
        except Exception:
            return
        for shape in found:
            self.viewport.draw_shape(shape, C.highlight, 3.0)

    def _follow_plane_picker(self) -> None:
        """A plane tool's picker follows the part: a work plane deleted or
        moved while it is up goes or moves with it, instead of staying on
        screen to be clicked and sketched on (GitHub #76)."""
        vp = self.viewport
        planes = self.document.planes
        shown = dict(vp._plane_picker)
        keep = {key: planes[key] for key in shown if key in planes}

        def same(key):
            try:
                return (vp._plane_picker_planes.get(key).to_dict()
                        == keep[key].to_dict())
            except Exception:
                return False
        if len(keep) == len(shown) and all(same(k) for k in keep):
            return
        vp.blockSignals(True)
        try:
            if keep:
                vp.show_plane_picker(keep, self._picker_size())
            else:
                vp.hide_plane_picker()
        finally:
            vp.blockSignals(False)

    def _draw_visible_planes(self) -> None:
        """Keep the switched-on datum and work planes on screen.

        Sketch mode clears them: once you are drawing on a plane, the other
        sheets are just clutter floating through the view.
        """
        if self.editor.active or self.viewport.plane_picker_active:
            self.viewport.hide_planes()
            if self.viewport.plane_picker_active:
                self._follow_plane_picker()
            self.viewport.redraw()
            return
        if self.in_assembly:
            # its own, not those of the part that was open before it
            self.assembly_ui.show_planes()
            self.viewport.redraw()
            return
        self.viewport.show_planes(self.document.visible_planes(),
                                  self._picker_size())
        # and the part's work points, each a marker where it is (#59)
        self.viewport.remove_drawn(getattr(self, "_work_points_drawn", []))
        with self.viewport.collecting() as drawn:
            for p in (getattr(self.document, "work_points", {}) or
                      {}).values():
                # a small dot, as Inventor's (no axes, no name)
                from OCP.Aspect import Aspect_TypeOfMarker
                self.viewport.draw_point(
                    tuple(p), C.warn, 9.0,
                    marker=Aspect_TypeOfMarker.Aspect_TOM_POINT)
        self._work_points_drawn = list(drawn)

    def _draw_decals(self) -> None:
        """The part's decals, their pictures on their faces."""
        from ..core.printjoints import DecalFeature
        doc = self.document
        rollback = getattr(doc, "rollback_index", None)
        out = []
        for i, f in enumerate(getattr(doc, "features", [])):
            if rollback is not None and i >= rollback:
                break
            if isinstance(f, DecalFeature) and not f.suppressed \
                    and f.patch is not None and f.image_path:
                out.append((f.patch, f.image_path))
        self.viewport.set_decals(out)

    def _draw_threads(self) -> None:
        """The part's cosmetic threads, drawn over their faces."""
        from ..core import threads
        wires = []
        try:
            drawn = threads.picture(threads.marks_of(self.document))
            wires = [drawn] if drawn is not None else []
        except Exception:  # noqa: BLE001
            wires = []
        # cosmetic knurls, drawn the same way
        from ..core.printjoints import KnurlFeature
        rollback = getattr(self.document, "rollback_index", None)
        for i, f in enumerate(getattr(self.document, "features", [])):
            if rollback is not None and i >= rollback:
                break
            if isinstance(f, KnurlFeature) and not f.suppressed \
                    and f.lines:
                wires += list(f.lines)
        self.viewport.set_cosmetic(wires)

    def _draw_visible_sketches(self) -> None:
        """Show finished sketches faintly, the way Inventor keeps them around.

        With their dimensions: making a sketch visible is how its sizes are
        brought back on screen.
        """
        if self.editor.active:
            # a sketch switched on or off from the tree mid-edit shows up,
            # or goes, behind the one being edited
            editing = getattr(self, "_sketch_feature_id", None)
            if editing is not None:
                self._set_references(editing)
                self.editor.render()
            return
        self.viewport.clear_overlay()
        units = getattr(self.document, "units", "mm") or "mm"
        pictures = []
        corners = []
        self.editor.image_store = self.document.images
        for feature in self.document.sketch_features():
            if feature.suppressed:
                continue
            if self.browser.is_sketch_hidden(feature.id, self.document):
                if feature.id in self.document.shown_construction:
                    self.editor.draw_reference(feature.sketch, units,
                                               construction_only=True)
                continue
            self.editor.draw_reference(feature.sketch, units)
            corners += sketch_corners(feature.sketch)
            pictures += self.editor._image_items(feature.sketch,
                                                 str(feature.id))
        self.viewport.fit_shown = corners
        self.viewport.show_images("visible", pictures)
        self._draw_curves()
        self._draw_work_axes()
        self.model_annotate.draw()
        self.comments.draw()
        self._show_tree_pick()

    def _set_references(self, feature_id: int) -> None:
        """The sketches shown with the one being edited, and their ids, so
        the editor can snap to them and tie what it projects to them."""
        refs = self._reference_sketches(feature_id)
        self.editor.references = refs
        self.editor.reference_ids = [self._feature_id_of_sketch(s)
                                     for s in refs]
        self.editor._model_snaps = None

    def _reference_sketches(self, feature_id: int) -> list:
        """The visible sketches above the one being edited, to show with it.

        Only those above: what comes later in the tree is rolled back while
        a sketch is edited, and a size taken from it would be a size taken
        from the future.
        """
        upto = self.document.index_of(feature_id)
        out = []
        for feature in self.document.sketch_features():
            if feature.id == feature_id or feature.suppressed:
                continue
            if self.document.index_of(feature.id) > upto:
                continue
            if self.browser.is_sketch_hidden(feature.id, self.document):
                continue
            out.append(feature.sketch)
        return out

    def _draw_ucs(self) -> None:
        reach = self._picker_size() * 0.35
        for name, plane in self.document.coordinate_systems().items():
            if name in self.document.hidden_planes:
                continue
            o = plane.origin
            for letter, d, colour in (("X", plane.xdir, "#d9433b"),
                                      ("Y", plane.ydir, "#4caf50"),
                                      ("Z", plane.normal, "#3f7fd9")):
                tip = tuple(o[i] + d[i] * reach for i in range(3))
                self.viewport.draw_edge(tuple(o), tip, colour, 2.6)
                self.viewport.draw_text(letter, tip, colour, 12.0)
            # its name in the corner the arrows leave free
            self.viewport.draw_text(name, tuple(
                o[i] - (plane.xdir[i] + plane.ydir[i]) * reach * 0.18
                for i in range(3)), C.warn, 13.0)

    def _draw_print_areas(self) -> None:
        """What the slicer reads and does not print: seen through, in the
        colour of what it is."""
        from ..core import printareas
        doc = self.document
        for body in doc.bodies:
            if body.valid and doc.is_print_area(body.name) \
                    and doc.body_visible(body.name):
                self.viewport.draw_ghost(body.shape, printareas.COLOURS[
                    doc.print_areas[body.name]["as"]])

    def _sketch_chosen(self, key: str) -> None:
        # the button stays the 2D sketch, whatever was last off its list
        self.sketch_button.set_current("sketch")
        self.sheet_sketch_button.set_current("sketch")
        if key == "sketch3d":
            from ..core.sketch3d import Sketch3DFeature
            self.new_feature(Sketch3DFeature)
        else:
            self.start_sketch()

    def _draw_curves(self) -> None:
        """The 3D sketches on show."""
        from ..core import sketch3d
        for feature in self.document.curve_features():
            if feature.suppressed or not feature.solved \
                    or self.browser.is_sketch_hidden(feature.id,
                                                     self.document):
                continue
            try:
                shape = kernel.compound([sketch3d.edge_of(s)
                                         for s in feature.solved])
            except Exception:                               # noqa: BLE001
                continue
            self.viewport.draw_shape(shape, C.sketch_line, 2.0,
                                     fittable=True)

    def _new_ucs(self) -> None:
        if self.in_part:
            taken = {f.name for f in self.document.features}
            n = 1
            while "UCS%d" % n in taken:
                n += 1
            self.new_feature(UCSFeature, name="UCS%d" % n)

    def _draw_work_axes(self) -> None:
        """Each work axis as a long dashed line through the model, named,
        and each UCS as three short arrows in the axes' colours."""
        self._draw_ucs()
        self._draw_print_areas()
        made = [f for f in self.document.features
                if isinstance(f, WorkAxisFeature) and not f.suppressed]
        if not made:
            return
        span = self._picker_size()
        for feature in made:
            axis = self.document.axes.get(feature.name)
            if axis is None:
                continue
            d = axis.direction
            centre = axis.origin
            if self.document.shape is not None:
                # centred on the model along the axis, not at its origin
                mid = kernel.shape_centre(self.document.shape)
                t = sum((mid[i] - centre[i]) * d[i] for i in range(3))
                centre = tuple(centre[i] + t * d[i] for i in range(3))
            a = tuple(centre[i] - d[i] * span for i in range(3))
            b = tuple(centre[i] + d[i] * span for i in range(3))
            self.viewport.draw_edge(a, b, "#c8a24f", 1.6, dashed=True)
            self.viewport.draw_text(feature.name, b, "#c8a24f", 13.0)

    # ============================================================ assemblies

    def toggle_component_tool(self, mode: Optional[str]) -> None:
        """Turn Free Move or Free Rotate on, or off when it is already on."""
        if not self.in_assembly:
            mode = None
        if mode is not None and self.assembly_ui.tool == mode:
            mode = None
        self.assembly_ui.begin_tool(mode)

    def show_milling(self) -> None:
        """The 3D Milling window for the part in front."""
        document = self.document if not self.in_assembly else None
        if document is None or not hasattr(document, "features"):
            QtWidgets.QMessageBox.information(
                self, "3D Milling", "Open the part to machine first.  From "
                "an assembly's Bill of Materials, right-click a part.")
            return
        from .mill_ui import MillWindow
        held = getattr(self, "_mill_windows", None)
        if held is None:
            held = self._mill_windows = {}
        window = held.get(id(document))
        if window is None or window.document is not document:
            window = held[id(document)] = MillWindow(self)
        dock = getattr(self, "_mill_dock", None)
        if dock is None:
            dock = self._mill_dock = QtWidgets.QDockWidget("3D Milling",
                                                           self)
            dock.setObjectName("MillDock")
            self.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
        if dock.widget() is not window:
            old = dock.widget()
            if old is not None:
                old.hide()
            dock.setWidget(window)
        dock.setWindowTitle(window.windowTitle())
        window.show()
        dock.show()
        dock.raise_()

    def machine_panel(self):
        """The one Machine panel, made when first wanted."""
        from .machine_ui import MachineWindow
        window = getattr(self, "_machine_window", None)
        if window is None:
            window = self._machine_window = MachineWindow(self)
            dock = self._machine_dock = QtWidgets.QDockWidget("Machine",
                                                              self)
            dock.setObjectName("MachineDock")
            dock.setWidget(window)
            self.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
            mill = getattr(self, "_mill_dock", None)
            if mill is not None:
                self.tabifyDockWidget(mill, dock)
        return window

    def _body_paint(self):
        """Solids with a colour of their own, for the viewport."""
        if self.in_assembly or self.in_cam or self.in_drawing:
            return []
        document = self.active_document
        from ..core import separate
        if separate.mode_of(document):
            return [(s, c) for _n, s, c in separate.part(document)]
        own = getattr(document, "body_colours", None) or {}
        looks = getattr(document, "body_appearances", None) or {}
        quilts = [(q.shape, C.surface) for q in
                  getattr(document, "quilts", None) or [] if q.valid]
        faces = list(document.painted_faces()) if getattr(
            document, "face_appearances", None) else []
        if not own and not looks:
            return quilts + faces
        # a colour of its own, or its own appearance's (Save Copy As Part)
        return [(b.shape, document.colour_of(b.name))
                for b in document.bodies
                if b.valid and (b.name in own or b.name in looks)] + quilts + faces

    def _body_textures(self):
        """Solids with an appearance of their own that has a picture, for
        the viewport to lay it over each."""
        if self.in_assembly or self.in_cam or self.in_drawing:
            return []
        document = self.active_document
        from ..core import separate
        if separate.mode_of(document):
            return []
        looks = getattr(document, "body_appearances", None) or {}
        if getattr(document, "face_appearances", None):
            from ..core import facepaint
            overrides = facepaint.resolve(document)[0]
            return [(piece, look) for b in document.bodies
                    if b.valid and b.name not in document.hidden_bodies
                    for piece, look in facepaint.pieces(b.shape, facepaint.decorated(
                        document.look_of(b.name), overrides.get(b.name)))
                    if look.pictured]
        out = []
        for b in getattr(document, "bodies", []) or []:
            if not b.valid or b.name not in looks:
                continue
            look = document.appearance_of(b.name)
            if look is not None and look.pictured:
                out.append((b.shape, look))
        if getattr(document, "quilts", None) and not looks and not (
                getattr(document, "body_colours", None)):
            # only the surfaces are painted: the solids keep the look of
            # the part's own material
            look = document.material_appearance
            solids = document.visible_shape()
            if solids is not None and look is not None and look.pictured:
                out.append((solids, look))
        return out

    def set_separate_colours(self, mode: str) -> None:
        """Display Separate Colors, for the file on screen: one of
        core.separate's ways, "" for its own appearances again.  It is how
        the file is looked at now: not saved, and not an edit."""
        from ..core import separate
        doc = self.active_document
        if self.in_cam or self.in_drawing or doc is None:
            self._sync_separate()
            return
        doc.separate_colours = separate.check(mode)
        if self.in_assembly:
            self.assembly_ui.show_components(keep_camera=True)
        else:
            self._show_again(doc)
            self._draw_visible_sketches()
        self._sync_separate()

    def _sync_separate(self) -> None:
        """The button as the file on screen is: its list for an assembly,
        a plain one for a part, whose bodies are all there is."""
        if not hasattr(self, "separate_part_btn"):
            return
        from ..core import separate
        several = self.in_assembly
        mode = separate.mode_of(self.active_document) \
            if several or self.in_part else ""
        self.separate_btn.setVisible(several)
        self.separate_part_btn.setVisible(not several)
        self.separate_btn.setChecked(bool(several and mode))
        self.separate_part_btn.setChecked(bool(not several and mode))
        if several and mode:
            self.separate_btn.set_current(mode)

    def redisplay_body_colours(self) -> None:
        document = self.active_document
        self._show_again(document)
        if self.in_part:
            self._draw_visible_sketches()
        self._refresh_trees()
        self._update_title()

    def add_to_library(self, folder: str = "", category: str = "",
                       keywords: str = "") -> str:
        """Your part promoted to the library: saved, then filed in one of
        your library folders under a category, with words to find it by
        (libsearch.promote)."""
        from ..core import libsearch, prefs

        if not self.in_part or not self.document.path:
            QtWidgets.QMessageBox.information(
                self, "Add to Library", "Save the part first.")
            return ""
        folders = list(prefs.prefs().library_folders)
        if not folder:
            if not folders:
                folder = QtWidgets.QFileDialog.getExistingDirectory(
                    self, "A folder for your library")
                if not folder:
                    return ""
                p = prefs.prefs()
                p.library_folders.append(folder)
                p.save()
            else:
                folder = folders[0]
        if not category:
            category, ok = QtWidgets.QInputDialog.getText(
                self, "Add to Library", "Category (folders by /):",
                QtWidgets.QLineEdit.Normal, "My Parts")
            if not ok:
                return ""
            keywords, ok = QtWidgets.QInputDialog.getText(
                self, "Add to Library", "Words to find it by:")
            if not ok:
                return ""
        self.save_document()
        target = libsearch.promote(self.document.path, folder, category,
                                   keywords)
        self.status_message.setText("In the library: %s" % target)
        return target

    def make_part_family(self, run: bool = True):
        """The open part as a part family: the window its table is filled
        in, filed in a library folder of your own from there."""
        from .families_ui import FamilyEditor

        if not self.in_part or not self.document.path:
            QtWidgets.QMessageBox.information(
                self, "Part Family", "Save the part first.")
            return None
        dialog = FamilyEditor(self, self.document)
        if run:
            dialog.exec()
            if dialog.filed is not None:
                self.status_message.setStyleSheet("")
                self.status_message.setText(
                    "%s is in the library, %d sizes." % (
                        dialog.filed.name, len(dialog.filed.rows)))
        return dialog

    def new_punch(self):
        from ..core.punches import PunchFeature
        return self.new_print_feature(PunchFeature)

    def new_print_feature(self, cls):
        """A printed-part feature, on the newest sketch when it takes one."""
        if not self.in_part:
            return None
        preset = {}
        if hasattr(cls, "sketch_id"):
            sketches = self.document.sketch_features()
            if not sketches:
                QtWidgets.QMessageBox.information(
                    self, cls.name, "This feature needs a sketch with "
                    "points or a region. Create one first.")
                return None
            preset["sketch_id"] = sketches[-1].id
        elif cls.type_name not in ("hinge", "coupon") \
                and self.document.shape is None:
            QtWidgets.QMessageBox.information(
                self, cls.name, "There is no body yet. Create one first.")
            return None
        self.new_feature(cls, **preset)
        return self._active_dialog

    def show_print_check(self):
        from .print_ui import PrintDialog
        if getattr(self.active_document, "shape", None) is None:
            self.status_message.setText("There is no body to print.")
            return None
        dialog = PrintDialog(self)
        dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        dialog.show()
        self._print_dialog = dialog
        return dialog

    def show_body_colours(self):
        from .print_ui import BodyColoursDialog
        if self.in_assembly or not getattr(self.active_document, "bodies",
                                           None):
            self.status_message.setText("Body colours are for a part's "
                                        "solids.")
            return None
        dialog = BodyColoursDialog(self)
        dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        dialog.show()
        return dialog

    def show_drawing_package(self):
        from .drawing_package import show
        show(self)

    def show_export_all(self):
        from .print_ui import ExportAllDialog
        dialog = ExportAllDialog(self)
        dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        dialog.show()
        return dialog

    def show_machine(self) -> None:
        """The Machine panel, for jogging or running a program."""
        self.machine_panel()
        self._machine_dock.show()
        self._machine_dock.raise_()

    def sync_assembly_tools(self) -> None:
        tool = self.assembly_ui.tool
        self.move_button.setChecked(tool == "move")
        self.rotate_button.setChecked(tool == "rotate")
        self.assembly_ui.relations.sync()
        if hasattr(self, "tweak_button"):
            self.tweak_button.setChecked(tool == "explode")

    def sync_explode_bar(self) -> None:
        """The Explode panel's lists, as the assembly and what is shown
        have them."""
        if not hasattr(self, "explode_combo"):
            return
        from ..core import explode
        document = self.assembly if self.in_assembly else None
        state = self.assembly_ui.explode
        views = explode.views_of(document) if document is not None else []
        shown = state.view(document) if document is not None else None
        for box in (self.explode_combo, self.explode_step):
            box.blockSignals(True)
            box.clear()
        self.explode_combo.addItem("Assembled", "")
        for view in views:
            self.explode_combo.addItem(view.name, view.name)
        at = self.explode_combo.findData(shown.name) if shown else 0
        self.explode_combo.setCurrentIndex(max(0, at))
        self.explode_step.addItem("All steps", 0)
        if shown is not None:
            for n in shown.steps():
                self.explode_step.addItem("Step %d" % n, n)
            at = self.explode_step.findData(state.step)
            self.explode_step.setCurrentIndex(max(0, at))
        self.explode_step.setEnabled(shown is not None)
        self.explode_combo.setEnabled(bool(views))
        for box in (self.explode_combo, self.explode_step):
            box.blockSignals(False)

    def selected_component(self) -> Optional[int]:
        picked = (self.assembly_ui.browser.selected_occurrence_ids()
                  or self.viewport.selected_components())
        return picked[0] if picked else None

    def delete_selected_component(self) -> None:
        occurrence_id = self.selected_component()
        if occurrence_id is not None:
            self.assembly_ui.delete_occurrence(occurrence_id)

    def open_selected_component(self) -> None:
        occurrence_id = self.selected_component()
        if occurrence_id is not None:
            self.assembly_ui.open_component(occurrence_id)

    def ground_selected_component(self) -> None:
        occurrence_id = self.selected_component()
        if occurrence_id is not None:
            self.assembly_ui.toggle_ground(occurrence_id)

    # ================================================================== CAM

    def toggle_cam_tool(self, mode: Optional[str]) -> None:
        """Turn dragging parts around the sheet on, or off when already on."""
        if not self.in_cam:
            mode = None
        if mode is not None and self.cam_ui.tool == mode:
            mode = None
        self.cam_ui.begin_tool(mode)

    def sync_cam_tools(self) -> None:
        self.cam_move_button.setChecked(self.cam_ui.tool == "move")

    def cut_face_of_selected(self) -> None:
        part_id = self.cam_ui.selected_part()
        if part_id is None:
            QtWidgets.QMessageBox.information(
                self, "Cut Face",
                "Select a part first, in the browser or on the sheet.")
            return
        self.cam_ui.cut_face_dialog(part_id)

    def open_selected_cam_part(self) -> None:
        part_id = self.cam_ui.selected_part()
        if part_id is not None:
            self.cam_ui.open_part(part_id)

    def delete_selected_cam_part(self) -> None:
        part_id = self.cam_ui.selected_part()
        if part_id is not None:
            self.cam_ui.delete_part(part_id)

    def rotate_selected_cam_part(self, delta: float) -> None:
        part_id = self.cam_ui.selected_part()
        if part_id is not None:
            self.cam_ui.rotate_part(part_id, delta)

    def mirror_selected_cam_part(self) -> None:
        part_id = self.cam_ui.selected_part()
        if part_id is not None:
            self.cam_ui.toggle_mirror(part_id)

    def move_selected_cam_part(self) -> None:
        part_id = self.cam_ui.selected_part()
        if part_id is not None:
            self.cam_ui.move_dialog(part_id)

    def reload_components(self) -> None:
        """Pick up part edits made outside this window."""
        if not self.in_assembly:
            return
        self.assembly.library.forget()
        report = self.assembly_ui.rebuild()
        self.status_message.setStyleSheet("")
        self.status_message.setText("Reloaded every component.  %s"
                                    % report.message)

    # ============================================================== features

    def another_feature(self, cls) -> None:
        """The panel's plus: the command just used, from the start."""
        if self._last_feature and self._last_feature[0] is cls:
            self.new_feature(cls, **self._last_feature[1])

    _last_feature = None

    def new_feature(self, cls, **preset) -> None:
        if not self.in_part:
            return
        self._last_feature = (cls, preset)
        if self.editor.active:
            self.finish_sketch()
        # a window still open is cancelled before anything is kept or
        # added, or its Cancel would take the new feature out again
        self.close_dialogs()
        needs_sketch = (ExtrudeFeature, RevolveFeature, HoleFeature,
                        SweepFeature, LoftFeature, CoilFeature)
        # a Hole with a flat face picked makes its own sketch there, as
        # Inventor's does (GitHub #76): it needs no sketch made first
        hole_face = self._hole_face() if cls is HoleFeature else None
        # with a body to drill, Hole can start empty and be placed by
        # picking a face in its dialog, as in Inventor (GitHub #76)
        placing = cls is HoleFeature and self.document.shape is not None
        if cls in needs_sketch and hole_face is None and not placing:
            wanted = 2 if cls in (SweepFeature, LoftFeature) else 1
            held = len(self.document.sketch_features())
            if cls is SweepFeature and held:
                held += len(self.document.curve_features())
            if held < wanted:
                QtWidgets.QMessageBox.information(
                    self, cls.name,
                    "This feature needs %s. Create %s first."
                    % ("two sketches" if wanted == 2 else "a sketch profile",
                       "them" if wanted == 2 else "one"))
                return
        if cls in (FilletFeature, ChamferFeature, ShellFeature,
                   FaceDraftFeature, CoreCavityFeature, PatternFeature,
                   MirrorFeature, MoveFeature, ThreadFeature,
                   ConvertMeshFeature) \
                and self.document.shape is None:
            QtWidgets.QMessageBox.information(
                self, cls.name,
                "There is no body yet. Create one first.")
            return

        snapshot = self.document.snapshot()
        was_modified = self.document.modified
        self.document.push_undo()

        feature = cls()
        if cls is HoleFeature:
            feature.process = "auto"        # by the part's material
        sketches = self.document.sketch_features()
        if cls in needs_sketch:
            # profile-driven features start blank on purpose - the user picks
            # the regions rather than the app guessing a sketch
            if cls is HoleFeature:
                own = self._hole_sketch(hole_face) if hole_face is not None \
                    else None
                if own is not None:
                    feature.sketch_id = own
                else:
                    # the newest sketch nothing uses yet; never one a
                    # feature already builds from, such as the sketch under
                    # the body the hole goes in, which then belonged to
                    # both (GitHub #76).  With none free the Hole starts
                    # empty and waits for a face to be picked.
                    used = self._sketches_in_use()
                    free = [k for k in sketches if k.id not in used]
                    feature.sketch_id = free[-1].id if free else 0
            # a sweep's path is picked in the view, curve by curve, as in
            # Inventor, rather than guessed as the newest sketch
            if cls is not HoleFeature and self.document.shape is not None:
                feature.operation = "join"
        for key, value in preset.items():
            setattr(feature, key, value)
        if cls is PatternFeature:
            feature.name = ("Circular Pattern" if feature.mode == "circular"
                            else "Rectangular Pattern")
        self.document.add_feature(feature, self._insert_index())
        self._open_dialog(feature, is_new=True, snapshot=snapshot)
        if self._active_dialog is not None:
            self._active_dialog._was_modified = was_modified
        if cls is HoleFeature:
            dialog = getattr(self, "_active_dialog", None)
            if dialog is not None and hasattr(dialog, "placed"):
                dialog.placed(feature.sketch_id if hole_face is not None
                              else 0)

    def press_pull(self) -> None:
        """Faces pulled about in the view; see presspull_ui."""
        if not self.in_part:
            return
        if self.editor.active:
            self.finish_sketch()
        if self.document.shape is None \
                and not self.document.sketch_features():
            QtWidgets.QMessageBox.information(
                self, "Press Pull",
                "There is no body yet. Create one first.")
            return
        from .presspull_ui import PressPullDialog
        self.close_dialogs()
        picked = self.viewport.selected_shapes()
        snapshot = self.document.snapshot()
        was_modified = self.document.modified
        self.document.push_undo()
        feature = DirectEditFeature(name="Press Pull", mode="size",
                                    distance="0")
        feature.suppressed = True
        self.document.add_feature(feature, self._insert_index())
        dialog = PressPullDialog(self, feature, True, snapshot)
        dialog._was_modified = was_modified
        self._show_dialog(dialog)
        if picked and dialog.take(picked[-1]):
            self.viewport.clear_selection()

    def _hole_face(self):
        """The flat face picked when Hole starts, or None."""
        try:
            faces = self.viewport.selected_faces()
        except Exception:                               # noqa: BLE001
            return None
        if len(faces) != 1 or self.document.shape is None:
            return None
        return faces[0] if plane_from_face(faces[0]) is not None else None

    def hole_face_at(self, x: int, y: int):
        """The flat face of the body under the pointer, or None."""
        shape = self._undrilled()
        ray = self.viewport.ray_at(x, y)
        if shape is None or ray is None:
            return None
        origin, way = ray
        try:
            box = kernel.bounding_box(shape)
            reach = 4.0 * math.dist(box[:3], box[3:]) + 1.0
            middle = [(box[k] + box[k + 3]) / 2.0 for k in range(3)]
            if sum((middle[k] - origin[k]) * way[k] for k in range(3)) < 0:
                way = tuple(-c for c in way)
            start = tuple(origin[k] - way[k] * reach for k in range(3))
            hit = kernel.first_hit(shape, start, way)
        except Exception:                               # noqa: BLE001
            return None
        if hit is None or plane_from_face(hit[0]) is None:
            return None
        return hit[0]

    def _undrilled(self):
        """The body as it is before the Hole whose window is open: a click
        in one of its holes is on the face it was drilled in."""
        hole = getattr(self._active_dialog, "feature", None)
        if isinstance(hole, HoleFeature):
            kept = self.document.preview_parts(hole.id)
            if kept and kept["before"]:
                return kernel.compound([s for _n, s in kept["before"]])
        return self.document.shape

    def hole_spot(self, face, x: int, y: int):
        """Where on ``face`` the pointer is: the middle of a round edge of
        it close by, as a sketch snaps to one, else the spot itself; None
        beside the face."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_CurveType
        best, gap = None, 12.0
        for edge in kernel.edges(face):
            curve = BRepAdaptor_Curve(edge)
            if curve.GetType() != GeomAbs_CurveType.GeomAbs_Circle:
                continue
            c = curve.Circle().Location()
            c = (c.X(), c.Y(), c.Z())
            sx, sy = self.viewport.project(c)
            off = math.hypot(sx - x, sy - y)
            if off < gap:
                best, gap = c, off
        if best is not None:
            return best
        plane, ray = plane_from_face(face), self.viewport.ray_at(x, y)
        if plane is None or ray is None:
            return None
        origin, way = ray
        slope = sum(a * b for a, b in zip(way, plane.normal))
        if abs(slope) < 1e-9:
            return None
        reach = -plane.distance_to(origin) / slope
        spot = tuple(o + w * reach for o, w in zip(origin, way))
        return spot if kernel.on_face(face, spot) else None

    def restore_hole(self, hole, own: int, kept: Optional[dict]) -> int:
        """Put back the sketch a Hole had on a face before the last click:
        ``kept`` as saved, or none; ``own`` is the one it has now."""
        if own and self.document.feature(own) is not None:
            self.document.remove_feature(own)
        hole.sketch_id = 0
        if kept is None:
            return 0
        sketch = SketchFeature.from_dict(kept)
        self.document.add_feature(sketch, self.document.index_of(hole.id))
        hole.sketch_id = sketch.id
        return sketch.id

    def place_hole(self, hole, face, previous: int = 0,
                   spot=None) -> Optional[int]:
        """Give ``hole`` a sketch of its own on ``face``, picked after
        Hole started, in place of ``previous``, the one made for it
        before; its point at ``spot``, or in the middle."""
        if previous and self.document.feature(previous) is not None:
            self.document.remove_feature(previous)
            hole.sketch_id = 0
            self.document.rebuild()
        made = self._hole_sketch(face, self.document.index_of(hole.id), spot)
        if made is not None:
            hole.sketch_id = made
            hole.points = []
        return made

    def _hole_sketch(self, face, index=None, spot=None) -> Optional[int]:
        """A sketch of the Hole's own on ``face``, with one centre point:
        where it was clicked, or else the middle of the face.  It goes
        just before the Hole, so the tree nests it under it."""
        from ..core.features import reversed_plane
        from ..core.naming import RefSet
        plane = plane_from_face(face)
        if plane is None:
            return None
        refs = RefSet()
        refs.capture_from(self.document.shape, "face", [face])
        ref = refs.refs[0] if refs.refs else None
        behind = self.viewport.eye_side(plane) < 0
        if behind:
            plane = reversed_plane(plane)
        plane.name = "Face"
        centre = spot or self._face_middle(face)
        sketch = SketchFeature()
        sketch.sketch = Sketch(plane, "Sketch")
        sketch.face_ref = ref
        sketch.reverse_face = behind
        u, v = plane.to_2d(centre)
        sketch.sketch.add_point(u, v)
        self.document.add_feature(
            sketch, self._insert_index() if index is None else index)
        sketch.sketch.name = sketch.name
        return sketch.id

    @staticmethod
    def _face_middle(face):
        """The centre of a face's round outline, or of the face."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.BRepTools import BRepTools
        from OCP.GeomAbs import GeomAbs_CurveType
        try:
            wire = BRepTools.OuterWire_s(face)
            edges = kernel.edges(wire)
            if edges:
                curve = BRepAdaptor_Curve(edges[0])
                if curve.GetType() == GeomAbs_CurveType.GeomAbs_Circle:
                    c = curve.Circle().Location()
                    return (c.X(), c.Y(), c.Z())
        except Exception:                               # noqa: BLE001
            pass
        return kernel.shape_centre(face)

    def _sketches_in_use(self) -> set:
        """Sketches a feature already builds from."""
        used = set()
        for f in self.document.features:
            sid = getattr(f, "sketch_id", 0)
            if sid:
                used.add(sid)
            profiles = getattr(f, "profiles", None)
            if profiles is not None and hasattr(profiles, "sketch_ids"):
                used.update(profiles.sketch_ids())
        return used

    def new_primitive(self, kind: str) -> None:
        if not self.in_part:
            return
        if self.editor.active:
            self.finish_sketch()
        self.close_dialogs()
        snapshot = self.document.snapshot()
        self.document.push_undo()
        feature = PrimitiveFeature()
        feature.kind = kind
        feature.name = kind.title()
        if kind == "cylinder":
            feature.a, feature.b, feature.c = "20", "40", "0"
        elif kind == "sphere":
            feature.a, feature.b, feature.c = "25", "0", "0"
        if self.document.shape is not None:
            feature.operation = "join"
        self.document.add_feature(feature, self._insert_index())
        self._open_dialog(feature, is_new=True, snapshot=snapshot)

    def _insert_index(self) -> Optional[int]:
        return self.document.rollback_index

    def edit_feature(self, feature_id: int) -> None:
        feature = self.document.feature(feature_id)
        if feature is None:
            return
        if isinstance(feature, SketchFeature):
            self.edit_sketch(feature_id)
            return
        # a window still open is cancelled first: that makes every feature
        # anew, and takes out the one it was adding
        self.close_dialogs()
        feature = self.document.feature(feature_id)
        if feature is None:
            return
        self.document.push_undo()
        self._open_dialog(feature, is_new=False)

    def _open_dialog(self, feature: Feature, is_new: bool,
                     snapshot: Optional[str] = None) -> None:
        self.close_dialogs()
        dialog = dialogs.dialog_for(self, feature, is_new, snapshot)
        if dialog is None:
            before = None if is_new else undostep.opened(
                self.document, self.document.snapshot())
            self.rebuild()
            if before is not None:
                # nothing to edit it with: nothing to undo either
                undostep.back(self.document, before)
                self._update_title()
            return
        self._show_dialog(dialog)

    def _show_dialog(self, dialog) -> None:
        self._active_dialog = dialog
        dialog.committed.connect(lambda fid: self._after_dialog(fid))
        dialog.cancelled.connect(lambda: self._after_dialog(None))
        self._position_dialog(dialog)
        dialog.show()
        dialog.raise_()

    def _position_dialog(self, dialog: QtWidgets.QDialog) -> None:
        """Top right of the 3D view, and always somewhere it can be seen.

        Worked out from the view itself: its geometry is relative to
        whatever holds it, not to the window, and taken as the window's it
        could put a dialog off the edge of the screen, where it is as good
        as lost.
        """
        # as wide as it will be: what it asks for before it is shown can be
        # less than the width it always has
        dialog.ensurePolished()
        dialog.adjustSize()
        size = dialog.geometry().size()     # some have a field called size
        view = self.viewport
        spot = view.mapToGlobal(QtCore.QPoint(
            max(0, view.width() - size.width() - 24), 18))
        screen = (QtGui.QGuiApplication.screenAt(spot)
                  or self.screen() or QtGui.QGuiApplication.primaryScreen())
        if screen is not None:
            room = screen.availableGeometry()
            spot.setX(max(room.left(), min(spot.x(),
                                           room.right() - size.width())))
            spot.setY(max(room.top(), min(spot.y(),
                                          room.bottom() - size.height())))
        dialog.move(spot)

    def _raise_dialogs(self) -> None:
        """Bring any open feature or constraint dialog back in front.

        They belong to the window and Windows keeps them above it, but a
        window that stopped answering for a while is swapped for a ghost
        copy, and coming back from that can leave a dialog behind it, out
        of sight, with the command still waiting on it.  So whenever the
        window is activated, its dialogs are put back on top.
        """
        for widget in QtWidgets.QApplication.topLevelWidgets():
            if (widget is not self and widget.isVisible()
                    and isinstance(widget, QtWidgets.QDialog)
                    and widget.parent() is self
                    and not widget.isModal()):
                widget.raise_()

    position_dialog = _position_dialog

    def _after_dialog(self, feature_id: Optional[int]) -> None:
        self.set_pick_mode(None)
        self._link_outside(feature_id)
        # a feature dialog's OK has just built and drawn the part with the
        # dialog closed; doing it again here drew every OK twice
        if not getattr(self, "_rebuilt_on_commit", False):
            self.rebuild()
        self._rebuilt_on_commit = False
        if feature_id is not None:
            self.browser.select_features([feature_id])

    def dialog_finished(self, dialog) -> None:
        if self._active_dialog is dialog:
            self._active_dialog = None
        if self._profile_dialog is dialog:
            self.set_profile_pick(None)
        if getattr(self, "_curve_dialog", None) is dialog:
            self.set_curve_pick(None)
        self.set_pick_mode(None)
        self._update_title()        # what its OK changed is there to save

    def close_dialogs(self) -> None:
        self.assembly_ui.close_dialogs()
        self.cam_ui.close_dialogs()
        self.drawing_ui.end_placement()
        if self._active_dialog is not None:
            dialog = self._active_dialog
            self._active_dialog = None
            dialog.close()

    def delete_feature(self, feature_id: int) -> None:
        feature = self.document.feature(feature_id)
        if feature is None:
            return
        dependents = self.document.dependents_of(feature_id)
        text = "Delete %s?" % feature.name
        if dependents:
            text += "\n\nThese features depend on it and will fail:\n  %s" % (
                "\n  ".join(f.name for f in dependents))
        # the sketches it was made from, that nothing else uses: offered to
        # go with it, ticked, as Inventor offers them (GitHub #51)
        own = self._consumed_sketches(feature)
        box = QtWidgets.QMessageBox(
            QtWidgets.QMessageBox.Question, "Delete", text,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, self)
        also = None
        if own:
            also = QtWidgets.QCheckBox(
                "Also delete %s, which it was made from"
                % ", ".join(s.name for s in own))
            also.setChecked(True)
            box.setCheckBox(also)
        if box.exec() != QtWidgets.QMessageBox.Yes:
            return
        self.document.push_undo()
        self.document.remove_feature(feature_id)
        if also is not None and also.isChecked():
            for sketch in own:
                self.document.remove_feature(sketch.id)
        self.rebuild()

    def _consumed_sketches(self, feature) -> list:
        """The sketches a feature was made from that no other feature uses,
        and that are not shared for others to use."""
        from ..core.features import SketchFeature
        doc = self.document
        out = []
        try:
            used = feature.depends_on()
        except Exception:                                  # noqa: BLE001
            return out
        for fid in used:
            sketch = doc.feature(fid)
            if not isinstance(sketch, SketchFeature):
                continue
            if getattr(sketch, "shared", False):
                continue
            others = [f for f in doc.dependents_of(fid)
                      if f.id != feature.id]
            if not others:
                out.append(sketch)
        return out

    def model_state_action(self, action: str, name: str = "",
                           new: str = "") -> None:
        """Activate, create, copy, rename or delete a model state."""
        document = self.document
        states = getattr(document, "model_states", None)
        if states is None or not self.in_part:
            return
        if self.editor.active:
            self.finish_sketch()
        self.close_dialogs()
        document.push_undo()
        try:
            if action == "activate":
                states.activate(document, name)
                said = "Model state %s is the part now." % name
            elif action == "new":
                made = states.create(document)
                said = ("Model state %s made from what the part is, and "
                        "active: changes to parameters, suppression, "
                        "properties and material are its own." % made)
            elif action == "copy":
                if name != states.active:
                    states.activate(document, name)
                made = states.create(document, "%s Copy" % name
                                     if "%s Copy" % name not in states
                                     else "")
                said = "Model state %s copied from %s." % (made, name)
            elif action == "rename":
                states.rename(document, name, new)
                said = "Model state %s is now %s." % (name, new)
            elif action == "delete":
                if QtWidgets.QMessageBox.question(
                        self, "Delete Model State",
                        "Delete the model state %s?" % name
                ) != QtWidgets.QMessageBox.Yes:
                    document._undo.pop()
                    return
                states.delete(document, name)
                said = "Model state %s deleted." % name
            else:
                return
        except (KeyError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, "Model States", str(exc))
            return
        self.rebuild(keep_camera=True)
        self.status_message.setStyleSheet("")
        self.status_message.setText(said)

    def delete_features_below(self) -> None:
        """Delete everything under the End of Part marker."""
        start = self.document.rollback_index
        if start is None:
            return
        doomed = self.document.features[start:]
        if not doomed:
            return
        names = [f.name for f in doomed]
        shown = names if len(names) <= 12 else names[:12] + [
            "... and %d more" % (len(names) - 12)]
        text = "Delete %d feature%s below the End of Part?\n\n  %s" % (
            len(names), "" if len(names) == 1 else "s", "\n  ".join(shown))
        if QtWidgets.QMessageBox.question(
                self, "Delete Below", text) != QtWidgets.QMessageBox.Yes:
            return
        self.document.push_undo()
        for feature in doomed:
            self.document.remove_feature(feature.id)
        self.document.rollback_index = None
        self.rebuild()
        self.status_message.setText(
            "Deleted %d feature%s." % (len(names),
                                       "" if len(names) == 1 else "s"))

    def delete_selected_feature(self) -> None:
        for fid in self.browser.selected_feature_ids():
            self.delete_feature(fid)
            return

    def rename_feature(self, feature_id: int, name: str) -> None:
        feature = self.document.feature(feature_id)
        if feature is None:
            return
        self.document.push_undo()
        old = feature.name
        feature.name = name
        if feature.type_name in ("workplane", "workaxis", "workpoint",
                                 "ucs") and old != name:
            # everything that names it follows the new name: the planes
            # built on it, the sketches on it, what extrudes to it
            from ..core.features import rename_datum
            rename_datum(self.document.features, old, name)
            for held in (self.document.planes, self.document.axes,
                         self.document.work_points):
                for key in [k for k in held if k == old
                            or k.startswith(old + ": ")]:
                    held[name + key[len(old):]] = held.pop(key)
            if old in self.document.hidden_planes:
                self.document.hidden_planes.discard(old)
                self.document.hidden_planes.add(name)
        self.document.modified = True
        self._refresh_trees()

    def toggle_suppress(self, feature_id: int) -> None:
        feature = self.document.feature(feature_id)
        if feature is None:
            return
        self.document.push_undo()
        feature.suppressed = not feature.suppressed
        self.rebuild()

    def edit_why(self, feature_id: int) -> None:
        from . import why_ui
        why_ui.ask(self, self.document, feature_id)

    def show_why(self) -> None:
        from . import why_ui
        why_ui.show(self, self.document)

    def edit_suppress_rule(self, feature_id: int) -> None:
        """A condition on the parameters that leaves the feature out while
        it holds: the ribs only on the big variant."""
        feature = self.document.feature(feature_id)
        if feature is None:
            return
        text, ok = QtWidgets.QInputDialog.getText(
            self, "Suppress If",
            "Leave %s out while this holds (empty: never)\n"
            "for example  w < 100   or   holes == 0 or thin > 0"
            % feature.name, QtWidgets.QLineEdit.Normal,
            getattr(feature, "suppress_if", ""))
        if not ok:
            return
        text = text.strip()
        if text:
            from ..core.params import ExpressionError, evaluate
            try:
                evaluate(text, self.document.params.scope())
            except ExpressionError as exc:
                QtWidgets.QMessageBox.warning(self, "Suppress If", str(exc))
                return
        self.document.push_undo()
        feature.suppress_if = text
        self.document.modified = True
        self.rebuild()

    def toggle_share(self, feature_id: int) -> None:
        feature = self.document.feature(feature_id)
        if not isinstance(feature, SketchFeature):
            return
        self.document.push_undo()
        feature.shared = not feature.shared
        self.document.modified = True
        self._refresh_trees()
        self._update_title()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "%s is now %s." % (feature.name,
                               "shared - it stays at the top of the tree"
                               if feature.shared
                               else "nested under the feature that uses it"))

    def move_feature(self, feature_id: int, delta: int) -> None:
        """A feature moved along the tree, if that leaves the part whole:
        never above what it is made from, and put back if the rebuild
        breaks a feature that was fine (GitHub #54)."""
        doc = self.document
        why = doc.move_blocked(feature_id, delta)
        if why:
            self.status_message.setStyleSheet("color: %s;" % C.warn)
            self.status_message.setText("Not moved: %s." % why)
            return
        failing = {f.id for f in doc.features if f.error}
        doc.push_undo()
        if not doc.move_feature(feature_id, delta):
            return
        self.rebuild()
        broken = [f.name for f in doc.features
                  if f.error and f.id not in failing]
        if broken:
            # put back exactly as it was, with nothing left to redo, and
            # say what the move would have broken
            doc.undo()
            if doc._redo:
                doc._redo.pop()
            self.rebuild()
            moved = doc.feature(feature_id)
            self.status_message.setStyleSheet("color: %s;" % C.warn)
            self.status_message.setText(
                "Not moved: there it breaks %s, so %s stays where it was."
                % (", ".join(broken[:3]), moved.name if moved else "it"))

    def reorder_feature(self, feature_id: int, new_index: int) -> None:
        current = self.document.index_of(feature_id)
        if current < 0 or current == new_index:
            return
        self.move_feature(feature_id, new_index - current)

    def set_rollback(self, index: Optional[int]) -> None:
        self.document.rollback_index = index
        self.rebuild()
        if index is None:
            self.status_message.setText("Rolled to the end of the part.")
        else:
            self.status_message.setText(
                "Rolled back to feature %d. New features insert here." % (index + 1))

    def _browser_selected(self, feature_id: int) -> None:
        feature = self.document.feature(feature_id)
        if feature is not None and feature.error:
            self.status_message.setText(feature.error)
            self.status_message.setStyleSheet("color: %s;" % C.error)
        else:
            self.status_message.setStyleSheet("")
            if feature is not None:
                self.status_message.setText(feature.summary())

    # =========================================================== work planes

    def start_work_axis(self) -> None:
        """A work axis, from whatever is selected if that can make one."""
        if not self.in_part:
            return
        preset = {}
        picked_edges = self.viewport.selected_edges()
        picked_faces = self.viewport.selected_faces()
        if self.document.shape is not None and (picked_edges or picked_faces):
            kind = "edge" if picked_edges else "face"
            refs = RefSet()
            refs.capture_from(self.document.shape, kind,
                              [(picked_edges or picked_faces)[0]])
            if refs.refs:
                preset = {"mode": "edge", "ref": refs.refs[0]}
        taken = {f.name for f in self.document.features}
        n = 1
        while "Work Axis%d" % n in taken:
            n += 1
        preset["name"] = "Work Axis%d" % n
        self.new_feature(WorkAxisFeature, **preset)

    def _pickable_planes(self) -> Dict[str, Any]:
        """Planes offered in the 3D viewport when creating a new work plane.

        Only planes currently visible in the document or currently selected in
        the model tree are shown, so creating a plane never floods the viewport
        with hidden planes (hidden planes can still be clicked in the tree).
        """
        from .browser import ROLE_ID, ROLE_KIND
        doc = self.document
        selected = set()
        for item in self.browser.selectedItems():
            kind = item.data(0, ROLE_KIND)
            if kind == "plane":
                selected.add(str(item.data(0, ROLE_ID)))
            elif kind == "feature":
                feat = doc.feature(int(item.data(0, ROLE_ID)))
                if isinstance(feat, WorkPlaneFeature):
                    selected.add(feat.name)
        return {
            name: plane for name, plane in doc.planes.items()
            if doc.plane_visible(name) or name in selected
        }

    def start_work_plane(self) -> None:
        """Pick a flat face or datum plane, then drag the new plane off it."""
        if not self.in_part:
            return
        if self.editor.active:
            self.finish_sketch()
        self.close_dialogs()

        self._plane_base = None
        self._plane_picks = []
        self._plane_tool_active = True
        self.viewport.plane_tool = True
        self.set_pick_mode("face")
        planes = self._pickable_planes()
        if planes:
            self.viewport.show_plane_picker(planes, self._picker_size())
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Work plane: drag off a face or plane for an offset, or click "
            "two lines, three points, a line and a point, or a line and then "
            "a face or plane to tilt from. Esc to cancel.")

    def _picker_size(self) -> float:
        size = 45.0
        if self.document.shape is not None:
            xmin, ymin, zmin, xmax, ymax, zmax = kernel.bounding_box(
                self.document.shape)
            size = max(xmax - xmin, ymax - ymin, zmax - zmin) * 0.75 or size
        return max(size, 25.0)

    PLANE_POINT_PIXELS = 9
    PLANE_LINE_PIXELS = 7

    def _sketches_on_show(self):
        """Every sketch drawn in the view now, and where it sits: (sketch,
        TopLoc_Location or None).  In a part, its sketches on show and the
        one being edited; in an assembly, its parts' sketches on show,
        where each part is placed."""
        if self.in_assembly:
            return [(sketch, occurrence.placement.location())
                    for occurrence, _sid, sketch
                    in self.assembly_ui._component_sketches()]
        out = []
        if self.editor.active and self.editor.sketch is not None:
            out.append((self.editor.sketch, None))
        for feature in self.document.sketch_features():
            if feature.suppressed or feature.sketch is self.editor.sketch \
                    or self.browser.is_sketch_hidden(feature.id,
                                                     self.document):
                continue
            out.append((feature.sketch, None))
        return out

    def sketch_geometry_at(self, x: int, y: int):
        """The sketch point, line, arc or circle under a click, as model
        geometry where it is drawn: (a vertex or an edge, what it is), or
        None.  A point beats a curve it is the end of, as it does in the
        sketcher."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.TopoDS import TopoDS
        from OCP.gp import gp_Pnt
        vp = self.viewport
        best_point, best_curve = None, None
        dp, dc = self.PLANE_POINT_PIXELS, self.PLANE_LINE_PIXELS
        for sketch, where in self._sketches_on_show():
            def placed(p, where=where):
                if where is None:
                    return p
                q = gp_Pnt(*p).Transformed(where.Transformation())
                return (q.X(), q.Y(), q.Z())

            for point in sketch.points.values():
                p3 = placed(sketch.plane.to_3d(point.x, point.y))
                sx, sy = vp.project(p3)
                d = math.hypot(sx - x, sy - y)
                if d < dp:
                    dp, best_point = d, p3
            for eid, entity in sketch.entities.items():
                if entity.kind not in ("line", "arc", "circle"):
                    continue
                try:
                    edge = kernel._sketch_edge(sketch, eid)
                except Exception:
                    edge = None
                if edge is None:
                    continue
                if where is not None:
                    edge = TopoDS.Edge_s(edge.Moved(where))
                curve = BRepAdaptor_Curve(edge)
                u0, u1 = curve.FirstParameter(), curve.LastParameter()
                steps = 1 if entity.kind == "line" else 48
                screen = []
                for i in range(steps + 1):
                    p = curve.Value(u0 + (u1 - u0) * i / steps)
                    screen.append(vp.project((p.X(), p.Y(), p.Z())))
                for (ax, ay), (bx, by) in zip(screen, screen[1:]):
                    dx, dy = bx - ax, by - ay
                    span = dx * dx + dy * dy
                    t = 0.0 if span == 0 else max(0.0, min(1.0, (
                        (x - ax) * dx + (y - ay) * dy) / span))
                    d = math.hypot(x - (ax + t * dx), y - (ay + t * dy))
                    if d < dc:
                        dc, best_curve = d, (edge, "Sketch " + {
                            "line": "line", "arc": "arc",
                            "circle": "circle"}[entity.kind])
        if best_point is not None:
            return (BRepBuilderAPI_MakeVertex(gp_Pnt(*best_point)).Vertex(),
                    "Sketch point")
        return best_curve

    def _plane_geometry_at(self, x: int, y: int):
        """A point or straight line under a click, for the Work Plane tool:
        of a sketch on show first, then of the body.  (kind, ref, shown)
        with kind "point" or "line", ref what the plane keeps of it, and
        shown its 3D point or ends to mark it by; None for nothing."""
        vp = self.viewport

        def along(a, b):
            (ax, ay), (bx, by) = vp.project(a), vp.project(b)
            dx, dy = bx - ax, by - ay
            span = dx * dx + dy * dy
            t = 0.0 if span == 0 else max(0.0, min(1.0, (
                (x - ax) * dx + (y - ay) * dy) / span))
            return math.hypot(x - (ax + t * dx), y - (ay + t * dy))

        from .sketch3d_ui import space_pick
        active = getattr(self._active_dialog, "feature", None)
        in_space = space_pick(self, x, y, getattr(active, "id", 0))
        if in_space is not None and in_space[0] == "point":
            return in_space
        best_point, best_line = None, in_space
        dp, dl = self.PLANE_POINT_PIXELS, self.PLANE_LINE_PIXELS
        for feature in self.document.sketch_features():
            if feature.suppressed or self.browser.is_sketch_hidden(
                    feature.id, self.document):
                continue
            s = feature.sketch
            used = {p for e in s.entities.values() for p in e.points}
            for pid in used:
                q = s.points.get(pid)
                if q is None:
                    continue
                p3 = s.plane.to_3d(q.x, q.y)
                sx, sy = vp.project(p3)
                d = math.hypot(sx - x, sy - y)
                if d < dp:
                    dp, best_point = d, ("point", {"sketch": feature.id,
                                                   "point": pid}, p3)
            for eid, entity in s.entities.items():
                if entity.kind != "line":
                    continue
                a, b = (s.points[p] for p in entity.points[:2])
                a3, b3 = s.plane.to_3d(a.x, a.y), s.plane.to_3d(b.x, b.y)
                d = along(a3, b3)
                if d < dl:
                    dl, best_line = d, ("line", {"sketch": feature.id,
                                                 "entity": eid}, (a3, b3))
        shape = self.document.shape
        if shape is not None and best_point is None:
            from OCP.BRep import BRep_Tool
            from OCP.BRepAdaptor import BRepAdaptor_Curve
            from OCP.GeomAbs import GeomAbs_Line
            from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
            from OCP.TopoDS import TopoDS
            vertices = kernel.explore(shape, TopAbs_VERTEX)
            if len(vertices) <= 5000:
                for v in vertices:
                    p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(v))
                    p3 = (p.X(), p.Y(), p.Z())
                    sx, sy = vp.project(p3)
                    d = math.hypot(sx - x, sy - y)
                    if d < dp:
                        dp, best_point = d, ("point", ("vertex", v), p3)
            if best_line is None:
                for e in kernel.explore(shape, TopAbs_EDGE):
                    curve = BRepAdaptor_Curve(TopoDS.Edge_s(e))
                    if curve.GetType() != GeomAbs_Line:
                        continue
                    a = curve.Value(curve.FirstParameter())
                    b = curve.Value(curve.LastParameter())
                    a3, b3 = (a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z())
                    d = along(a3, b3)
                    if d < dl:
                        dl, best_line = d, ("line", ("edge", e), (a3, b3))
        found = best_point or best_line
        if found is None:
            return None
        kind, ref, shown = found
        if isinstance(ref, tuple):
            # a piece of the body, kept by its name in the body
            refs = RefSet()
            refs.capture_from(shape, ref[0], [ref[1]])
            if not refs.refs:
                return None
            ref = {ref[0]: refs.refs[0].to_dict()}
        return kind, ref, shown

    def _plane_mark_picks(self) -> None:
        """The picks so far, picked out in the view."""
        vp = self.viewport
        vp.clear_preview()
        for kind, _ref, shown in self._plane_picks:
            if kind == "point":
                vp.draw_point(shown, C.warn, 4.0, preview=True)
            else:
                vp.draw_edge(shown[0], shown[1], C.warn, 3.0, preview=True)
        vp.redraw()

    def plane_action(self, what: str, feature_id: int):
        """A work plane's own right-click actions: a new offset typed in,
        what it is made from picked again, or a sketch on it."""
        if what == "redefine_sketch":
            return self.redefine_sketch(feature_id)
        feature = self.document.feature(feature_id) \
            if hasattr(self.document, "feature") else None
        if what == "ucs" and isinstance(feature, UCSFeature):
            self.work_pick.start("ucs", "points")
            self.work_pick.target = feature
            return feature
        if not isinstance(feature, WorkPlaneFeature):
            return None
        if what == "sketch":
            return self.start_sketch_on_plane(feature.name)
        if what == "redefine":
            self.start_work_plane()
            self._plane_redefine = feature.id
            self.status_message.setText(
                "Redefine %s: drag off a face or plane, or click two lines, "
                "three points, a line and a point, or a line and a face. "
                "Esc keeps it as it is." % feature.name)
            return feature
        if what == "offset":
            text, ok = QtWidgets.QInputDialog.getText(
                self, "Edit Offset",
                "%s: how far it stands off what it is made from (mm, or a "
                "parameter)" % feature.name, text=feature.offset)
            if not ok or not text.strip():
                return None
            return self.set_plane_offset(feature.id, text.strip())
        return None

    def set_plane_offset(self, feature_id: int, offset: str):
        """A work plane's offset changed, and the part built again."""
        feature = self.document.feature(feature_id)
        self.document.push_undo()
        feature.offset = offset
        self.document.modified = True
        return self.rebuild()

    def _redefined_plane(self):
        """The plane Redefine is picking again, taken off the tool."""
        fid = getattr(self, "_plane_redefine", None)
        self._plane_redefine = None
        feature = self.document.feature(fid) if fid else None
        return feature if isinstance(feature, WorkPlaneFeature) else None

    def _plane_from_picks(self, mode: str, refs, angle: str = "0") -> None:
        """Make the plane the picks describe, and open it to adjust; or,
        redefining one, make that one from them instead."""
        target = self._redefined_plane()
        self._end_plane_tool()
        if self._active_dialog is not None:
            self.close_dialogs()
            target = target and self.document.feature(target.id)
        if target is not None:
            self.document.push_undo()
            target.mode, target.refs = mode, list(refs)
            target.face_ref = None
            target.offset, target.angle, target.flip = "0", angle, False
            self.rebuild()
            self._open_dialog(target, is_new=False)
            return
        snapshot = self.document.snapshot()
        self.document.push_undo()
        feature = WorkPlaneFeature()
        feature.mode, feature.refs = mode, list(refs)
        feature.offset, feature.angle = "0", angle
        self.document.add_feature(feature, self._insert_index())
        self._open_dialog(feature, is_new=True, snapshot=snapshot)

    def _plane_take_pick(self, pick) -> None:
        """A point or line clicked in the Work Plane tool: once the picks
        say what plane they mean, it is made."""
        picks = self._plane_picks
        picks.append(pick)
        kinds = [p[0] for p in picks]
        refs = [p[1] for p in picks]
        if kinds == ["line", "line"]:
            self._plane_from_picks("two_lines", refs)
            return
        if kinds == ["point"] * 3:
            self._plane_from_picks("three_points", refs)
            return
        if sorted(kinds) == ["line", "point"]:
            self._plane_from_picks("line_point", refs)
            return
        if kinds not in (["line"], ["point"], ["point", "point"]):
            # a point, a point and then a line: start again from the line
            del picks[:-1]
        self._plane_mark_picks()
        self.status_message.setStyleSheet("")
        if [p[0] for p in picks] == ["line"]:
            self.status_message.setText(
                "Line picked: now another line, a point the plane goes "
                "through square to it, or a face or plane to tilt from.")
        else:
            self.status_message.setText(
                "%d point(s) picked: pick %s, or a line to make a plane "
                "square to it." % (len(picks), "two more" if len(picks) == 1
                                   else "one more"))

    def _plane_tool_pressed(self) -> None:
        """A face or datum plane was pressed - begin the pull-off drag; or
        a point or line clicked, to work the plane out from."""
        if not self._plane_tool_active:
            return
        if self.in_assembly and self.assembly_ui.work_tool_active():
            self.assembly_ui.work_tool_pressed()
            return

        pos = getattr(self.viewport, "_press_pos", None)
        pick = (self._plane_geometry_at(pos.x(), pos.y())
                if pos is not None else None)
        if pick is not None:
            self.viewport.clear_selection()
            self._plane_take_pick(pick)
            return
        picks = getattr(self, "_plane_picks", [])
        if [p[0] for p in picks] == ["line"]:
            # a line, then a face or plane it runs alongside: the plane
            # through the line at an angle to that one
            datum = self.viewport.picked_plane()
            if datum is not None:
                ref = {"plane": datum}
            else:
                faces = self.viewport.selected_faces()
                refs = RefSet()
                if faces:
                    refs.capture_from(self.document.shape, "face", [faces[0]])
                if not refs.refs:
                    return
                ref = {"face": refs.refs[0].to_dict()}
            self._plane_from_picks("line_plane", [picks[0][1], ref], "90")
            return

        datum = self.viewport.picked_plane()
        if datum is not None:
            source = self.document.planes.get(datum) or STANDARD_PLANES["XY"]
            base = SketchPlane(source.origin, source.normal, source.xdir,
                               source.name)
            ref = None
            centre = (0.0, 0.0)
        else:
            faces = self.viewport.selected_faces()
            if not faces:
                return
            base = plane_from_face(faces[0])
            if base is None:
                self.status_message.setStyleSheet("color: %s;" % C.warn)
                self.status_message.setText(
                    "That face is not flat - pick a planar face.")
                return
            refs = RefSet()
            refs.capture_from(self.document.shape, "face", [faces[0]])
            ref = refs.refs[0] if refs.refs else None
            # draw the preview over the face itself, not the surface anchor
            centre = base.to_2d(kernel.shape_centre(faces[0]))

        self._plane_base = (base, ref, datum, centre)
        self.viewport.hide_plane_picker()
        self.viewport.clear_selection()
        self.viewport.begin_axis_drag(base.origin, base.normal)
        self._plane_drag_moved(0.0)

    def _plane_drag_moved(self, distance: float) -> None:
        if self.in_assembly and self.assembly_ui.work_tool_active():
            self.assembly_ui.work_drag_moved(distance)
            return
        if self._plane_base is None:
            return
        base, _ref, _datum, centre = self._plane_base
        n = base.normal
        origin = tuple(base.origin[i] + n[i] * distance for i in range(3))
        preview = SketchPlane(origin, base.normal, base.xdir, "Work Plane")

        size = self._picker_size() * 0.7
        anchor = base.to_3d(centre[0], centre[1])
        moved = tuple(anchor[i] + n[i] * distance for i in range(3))

        self.viewport.clear_preview()
        # a little stronger than the planes at rest, being the one that is
        # moving, but still see-through so the part shows how far it went
        self.viewport.draw_plane(preview, size, C.warn, preview=True,
                                 transparency=0.82, centre=centre)
        self.viewport.draw_edge(anchor, moved, C.warn, 1.6, preview=True,
                                dashed=True)
        self.viewport.draw_text(
            "%.2f mm" % distance,
            preview.to_3d(centre[0] + size * 0.08, centre[1] + size * 0.08),
            C.warn, 16.0, preview=True)
        self.viewport.redraw()
        self.status_message.setText("Offset %.2f mm - release to place." % distance)

    def _plane_drag_finished(self, distance: float) -> None:
        if self.in_assembly and self.assembly_ui.work_tool_active():
            self.assembly_ui.work_drag_finished(distance)
            return
        if self._plane_base is None:
            return
        base, ref, datum, _centre = self._plane_base
        target = self._redefined_plane()
        self._end_plane_tool()
        if self._active_dialog is not None:
            self.close_dialogs()
            target = target and self.document.feature(target.id)
        if target is not None:
            # redefined as an offset off what was dragged from
            self.document.push_undo()
            target.mode, target.refs = "offset", []
            target.face_ref = ref
            target.base = datum or "XY"
            target.offset = "%.3g" % distance
            target.angle, target.flip = "0", False
            self.rebuild()
            self._open_dialog(target, is_new=False)
            return

        snapshot = self.document.snapshot()
        self.document.push_undo()

        feature = WorkPlaneFeature()
        feature.face_ref = ref
        feature.base = datum or "XY"
        # a plain click without dragging gets a sensible starting offset
        feature.offset = "%.3g" % (distance if abs(distance) > 0.05 else 10.0)
        self.document.add_feature(feature, self._insert_index())
        self._open_dialog(feature, is_new=True, snapshot=snapshot)

    def _end_plane_tool(self) -> None:
        in_assembly = self.in_assembly
        if in_assembly and self.assembly_ui.work_tool_active():
            self.assembly_ui.end_work_tool()
        self._plane_tool_active = False
        self._plane_base = None
        self._plane_picks = []
        self._plane_redefine = None
        self.viewport.plane_tool = False
        self.viewport.end_axis_drag()
        self.viewport.hide_plane_picker()
        self.viewport.clear_preview()
        self.set_pick_mode(None)
        if in_assembly:
            # an assembly picks faces and edges of its components at rest
            self.viewport.set_selection_mode("assembly")

    # ================================================================ sketch

    def check_sketch_profile(self) -> None:
        if self.editor.sketch is not None:
            from .profile_check import ProfileCheck
            ProfileCheck(self.editor, self).exec()

    def start_sketch(self) -> None:
        """Offer the datum planes (and any flat model face) to sketch on."""
        if not self.in_part:
            return
        if self.editor.active:
            self.finish_sketch()
            return
        if self._sketch_on_what_is_picked():
            return

        self._pending_plane_pick = True
        self.set_pick_mode("face")
        doc = self.document
        planes = doc.planes
        if doc.shape is not None and not doc.shape.IsNull():
            # A part with a body offers its faces, and the work planes you
            # made; the origin planes laid over the model covered the very
            # faces you were after (GitHub #41), so they are picked in the
            # tree instead.
            planes = {k: v for k, v in planes.items()
                      if k not in ("XY", "XZ", "YZ")}
        if planes:
            self.viewport.show_plane_picker(planes, self._picker_size())

        if self.document.shape is None:
            self.viewport.set_view("iso")
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Pick a plane to sketch on: the three origin planes are shown, "
            "or click any flat face of the model. Esc to cancel."
            if self.document.shape is None else
            "Click a flat face of the model to sketch on, or a plane in the "
            "tree. Esc to cancel.")

    def _sketch_on_what_is_picked(self) -> bool:
        """A plane or one flat face picked before the button was pressed is
        what to sketch on, as in Inventor: it is not asked for again."""
        datum = self.viewport.picked_plane()
        if datum is not None:
            self.viewport.hide_plane_picker()
            self.set_pick_mode(None)
            self.start_sketch_on_plane(datum)
            return self.editor.active
        faces = self.viewport.selected_faces()
        return (len(faces) == 1 and plane_from_face(faces[0]) is not None
                and self.sketch_on_face(faces[0]))

    def start_sketch_on_plane(self, key: str) -> None:
        plane = STANDARD_PLANES.get(key) or self.document.planes.get(key)
        if plane is None:
            return
        # kept by name, so the sketch moves when a work plane does
        self._begin_sketch(SketchPlane(plane.origin, plane.normal, plane.xdir,
                                       plane.name), None, plane_ref=key)

    def sketch_on_face(self, face) -> bool:
        """Start a sketch on a flat face, facing the side it is seen from.

        A face's own axis points whichever way its surface was made, into
        the part as often as out of it, and the sketch used to take that
        side: the view swung round behind the face and an extrusion went
        into the body. The sketch faces the camera instead, and remembers
        that it does, so it keeps facing that way through every rebuild.
        """
        plane = plane_from_face(face)
        if plane is None:
            self.status_message.setText(
                "That face is not flat - pick a planar face.")
            return False
        from ..core.features import reversed_plane
        from ..core.naming import RefSet
        refs = RefSet()
        refs.capture_from(self.document.shape, "face", [face])
        ref = refs.refs[0] if refs.refs else None
        self._pending_plane_pick = False
        self.viewport.hide_plane_picker()
        self.set_pick_mode(None)
        behind = self.viewport.eye_side(plane) < 0
        if behind:
            plane = reversed_plane(plane)
        plane.name = "Face"
        self._begin_sketch(plane, ref, reverse_face=behind)
        return True

    def redefine_sketch(self, feature_id: int):
        """Move a sketch to another plane or face, as Inventor's Redefine.

        The model is rolled back to just before the sketch, so only what
        existed when it was made can be picked: a face of something built
        after it, or from it, would be the sketch standing on itself.  What
        is drawn keeps its place on the sketch, and the features built from
        it follow it to the new plane.
        """
        feature = self.document.feature(feature_id) \
            if hasattr(self.document, "feature") else None
        if not isinstance(feature, SketchFeature):
            return None
        if self.editor.active:
            self.finish_sketch()
        self.close_dialogs()
        self._sketch_redefine = (feature.id, self.document.rollback_index)
        self.document.rollback_index = self.document.index_of(feature.id)
        self.document.rebuild()
        self.viewport.set_shape(
            self.document.shown_shape(), keep_camera=True,
            appearance=self.document.material_appearance)
        self._refresh_trees()
        self._pending_plane_pick = True
        self.set_pick_mode("face")
        self.viewport.show_plane_picker(self.document.planes,
                                        self._picker_size())
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Redefine %s: pick the plane or flat face to move it to. Esc "
            "keeps it where it is." % feature.name)
        return feature

    def _end_sketch_redefine(self):
        """The sketch Redefine is moving, with the model rolled forward
        again to where it was."""
        held = getattr(self, "_sketch_redefine", None)
        self._sketch_redefine = None
        if held is None:
            return None
        fid, saved = held
        self.document.rollback_index = saved
        feature = self.document.feature(fid)
        return feature if isinstance(feature, SketchFeature) else None

    def _cancel_sketch_redefine(self) -> None:
        if getattr(self, "_sketch_redefine", None) is None:
            return
        self._end_sketch_redefine()
        self.rebuild()

    def _begin_sketch(self, plane: SketchPlane, face_ref,
                      reverse_face: bool = False,
                      plane_ref: str = "") -> None:
        if getattr(self, "_sketch_redefine", None) is not None:
            target = self._end_sketch_redefine()
            self._pending_plane_pick = False
            self.viewport.hide_plane_picker()
            if target is None:
                self.rebuild()
                return
            self.document.push_undo()
            target.face_ref = face_ref
            target.reverse_face = reverse_face
            target.plane_ref = plane_ref
            target.reverse_plane = False
            target.sketch.plane = plane
            self.document.modified = True
            self.rebuild()
            self.status_message.setText("%s is now on %s."
                                        % (target.name, plane.name))
            return
        self.close_dialogs()
        self._pending_plane_pick = False
        self.viewport.hide_plane_picker()
        self.document.push_undo()
        feature = SketchFeature()
        feature.sketch = Sketch(plane, "Sketch")
        feature.face_ref = face_ref
        feature.reverse_face = reverse_face
        feature.plane_ref = plane_ref
        self.document.add_feature(feature, self._insert_index())
        feature.sketch.name = feature.name
        self.rebuild()
        self.edit_sketch(feature.id)
        self._autoproject(feature)

    def _autoproject(self, feature) -> int:
        """The new sketch's face projected onto it, when Application
        Options say so."""
        from ..core import prefs as user_prefs
        if feature.face_ref is None or not self.editor.active \
                or not user_prefs.prefs().sketch_autoproject:
            return 0
        face = feature.face_ref.resolve(self.document.shape)
        if face is None:
            return 0
        made = self.editor.project_one(face, body=self.document.shape)
        if made:
            self.status_message.setText(
                "Editing %s, its face projected: %d edge(s)" % (
                    feature.name, made))
        return made

    def edit_sketch(self, feature_id: int) -> None:
        feature = self.document.feature(feature_id)
        if not isinstance(feature, SketchFeature):
            return
        self.close_dialogs()
        self._pending_plane_pick = False
        self._sketch_feature_id = feature_id

        # roll the model back so the sketch is edited against the body that
        # existed when it was created, exactly like Inventor
        self._saved_rollback = self.document.rollback_index
        self.document.rollback_index = self.document.index_of(feature_id) + 1
        self.document.rebuild()
        self.viewport.set_shape(
            self.document.shown_shape(), keep_camera=True,
            appearance=self.document.material_appearance)

        # where the camera was, to go back to when the sketch is finished
        # rather than to a fixed view the person never chose
        self._camera_before_sketch = self.viewport.camera_state()
        self._set_references(feature_id)
        # a first dimension sizes the sketch only while there is no body
        # yet for it to be out of proportion with
        self.editor.autoscale = self.document.shape is None
        # the part as it stands under the sketch: its corners and edge
        # middles are places to snap to
        self.editor.set_model_shape(self.document.shape)
        self.editor.edge_dimensions = True
        # the part keeps the pictures a sketch traces over
        self.editor.image_store = self.document.images
        self.editor.image_adder = self.document.add_image
        # the visible sketches' pictures go while one is edited: its own
        # are drawn by the editor, where they can be moved
        self.viewport.show_images("visible", [])
        self.editor.begin(feature.sketch, self.document.parameter_view())
        self._draw_visible_planes()      # clears them while sketching
        # swing round to the plane rather than snapping, so it stays obvious
        # which way the model turned
        span, middle = self._sketches_extent()
        from ..core import prefs as user_prefs
        if user_prefs.prefs().sketch_look_at:
            self.viewport.look_at_plane(feature.sketch.plane, fit=True,
                                        animate=True, default_span=span,
                                        around=middle)
        self.viewport.refresh_grid()
        self.ribbon.set_tab_visible(TAB_SKETCH, True)
        self.ribbon.show_tab(TAB_SKETCH)
        self.sketch_toggles.setVisible(True)
        self._place_sketch_toggles()
        if self.slice_btn.isChecked():
            self.set_slice_graphics(True)
        self._refresh_trees()
        self.status_message.setText("Editing %s" % feature.name)
        self._sync_tool_buttons()

    def finish_sketch(self) -> None:
        if not self.editor.active:
            return
        self._clear_hovered_edge()
        if getattr(self.drawing_ui, "sheet_sketch_active", False):
            # a sketch on a drawing: it goes back into the drawing
            self.drawing_ui.finish_drawing_sketch()
            self.ribbon.set_hint("")
            self.status_sketch.setText("")
            self.status_fix.hide()
            return
        if self.asm_sketch.editing:
            # a sketch of the assembly's own: it goes into the assembly
            self.asm_sketch.finish()
            return
        # the sketch's own edits become the part's undo steps, one each, so
        # after Finish Sketch Ctrl+Z goes back through them one at a time
        # rather than taking the whole sketch away (or, for a sketch opened
        # to edit, skipping past it to whatever came before)
        steps = list(getattr(self.editor, "_undo_stack", []))
        sketch_id = self._sketch_feature_id
        self.editor.end()
        self._sketch_feature_id = None
        if sketch_id is not None:
            self.document.push_sketch_steps(sketch_id, steps)
        self.document.rollback_index = getattr(self, "_saved_rollback", None)
        self.ribbon.show_tab(TAB_SHEET if self._is_sheet_metal()
                             else TAB_MODEL)
        self.ribbon.set_tab_visible(TAB_SKETCH, False)
        self.sketch_toggles.setVisible(False)
        self._place_sketch_toggles()
        self.viewport.set_clip("slice", None)
        self.ribbon.set_hint("")
        self.status_sketch.setText("")
        self.status_fix.hide()
        self.status_message.setStyleSheet("")
        self.status_message.setText("Sketch finished.")
        self.rebuild()
        before = getattr(self, "_camera_before_sketch", None)
        self._camera_before_sketch = None
        if before is not None:
            # swung back the way it swung in, so it is clear where you are
            self.viewport.animate_to(
                lambda: self.viewport.restore_camera(before))
        else:
            self.viewport.set_view("iso")
        self._sync_tool_buttons()

    def build_sketch_menu(self, menu: QtWidgets.QMenu) -> QtWidgets.QMenu:
        """The right-click menu while a sketch is open.

        Built apart from the event that shows it, so what the user gets can
        be read back without having to put a menu on screen.
        """
        # a dimension under the cursor gets its own choices first: it is
        # picked, so it is plain which one they are about
        if self.editor.tool == "offset":
            both = menu.addAction("Both Sides")
            both.setCheckable(True)
            both.setChecked(self.editor.offset_both)
            both.setToolTip("Offset the same distance to each side at once")
            both.toggled.connect(self.editor.set_offset_both)
            menu.addSeparator()
        cid = self._dimension_under_menu()
        if cid is not None:
            # on one of several picked, the choices are about all of them;
            # anywhere else that one alone is picked first
            if cid not in self.editor.selected_dimensions:
                self.editor.select_constraint(cid)
            cids = list(self.editor.selected_dimensions) or [cid]
            constraints = self.editor.sketch.constraints
            several = len(cids) > 1
            delete = menu.addAction(
                icons.icon("delete", 16),
                "Delete %d Dimensions" % len(cids) if several
                else "Delete Dimension")
            delete.triggered.connect(
                lambda _=False, c=tuple(cids):
                self.editor.delete_dimensions(c))
            driven = menu.addAction("Driven Dimension")
            driven.setCheckable(True)
            driven.setChecked(all(not constraints[c].driving for c in cids))
            driven.setToolTip("A driven dimension reads the sketch instead "
                              "of holding it, shown in brackets")
            driven.toggled.connect(
                lambda on, c=tuple(cids):
                [self.editor.set_driven(k, on) for k in c])
            to_axis = [c for c in cids if constraints[c].kind == "distance_pl"]
            if to_axis:
                # Inventor's linear diameter: a point to a revolve's axis,
                # dimensioned as the diameter it turns (FreeCAD #7334)
                linear = menu.addAction("Linear Diameter")
                linear.setCheckable(True)
                linear.setChecked(all(constraints[c].linear_diameter
                                      for c in to_axis))
                linear.setToolTip("Read this distance to a centre line as "
                                  "the diameter it makes when revolved")
                linear.toggled.connect(
                    lambda on, c=tuple(to_axis):
                    self.editor.set_linear_diameter(c, on))
            menu.addSeparator()

        # a constraint's symbol under the cursor: its own choices too
        # (FreeCAD #11413)
        badge = self._badge_under_menu()
        if badge is not None and cid is None:
            editor = self.editor
            constraint = editor.sketch.constraints.get(badge)
            kind = (constraint.kind.replace("_", " ").title()
                    if constraint is not None else "")
            editor.selected_constraint = badge
            editor.render()
            menu.addAction(icons.icon("delete", 16),
                           "Delete %s Constraint" % kind).triggered.connect(
                lambda _=False, b=badge: editor.delete_constraint(b))

            def pick_geometry(_=False, b=badge):
                c = editor.sketch.constraints.get(b)
                if c is None:
                    return
                editor.selected_entities = [e for e in c.entities
                                            if e in editor.sketch.entities]
                editor.selected_points = [p for p in c.points
                                          if p in editor.sketch.points]
                editor.render()
            menu.addAction("Select Its Geometry").triggered.connect(
                pick_geometry)
            menu.addSeparator()

        # Right-clicking a spline (or having 2 adjacent spline vertices
        # selected) offers Insert Vertex / Delete Vertex directly.
        if cid is None and badge is None:
            spline_hit = self._spline_under_menu()
            adj_pair = self.editor.adjacent_spline_pair()
            added_spline_action = False
            if spline_hit is not None:
                seid, spid, suv = spline_hit
                if spid is not None and self.editor.sketch.can_remove_spline_vertex(seid, spid):
                    menu.addAction(
                        icons.icon("delete", 16), "Delete Vertex"
                    ).triggered.connect(
                        lambda _=False, e=seid, p=spid:
                        self.editor.delete_spline_vertex(e, p))
                    added_spline_action = True
                if spid is None:
                    menu.addAction(
                        icons.icon("point", 16), "Insert Vertex"
                    ).triggered.connect(
                        lambda _=False, e=seid, uv=suv:
                        self.editor.insert_spline_vertex(e, uv=uv))
                    added_spline_action = True
            elif adj_pair is not None:
                seid, sidx = adj_pair
                menu.addAction(
                    icons.icon("point", 16), "Insert Vertex"
                ).triggered.connect(
                    lambda _=False, e=seid, idx=sidx:
                    self.editor.insert_spline_vertex(e, after_index=idx))
                added_spline_action = True
            if added_spline_action:
                menu.addSeparator()

        # a copy, or what is copied: the pattern it is in (Inventor's own
        # words for it)
        pattern = self._pattern_under_menu()
        if pattern is not None:
            from ..core import sketchedit
            from .sketch_pattern import open_pattern

            def change(what, p=pattern.id):
                self.editor.begin_change()
                what(self.editor.sketch, p)
                self.editor._touch()
            menu.addAction(
                icons.icon("pattern" if pattern.kind == "rect"
                           else "pattern_circ", 16), "Edit Pattern"
            ).triggered.connect(
                lambda _=False, p=pattern: open_pattern(self, p.kind, p))
            menu.addAction(icons.icon("delete", 16), "Delete Pattern"
                           ).triggered.connect(
                lambda _=False: change(sketchedit.remove_pattern))
            menu.addAction("Break Pattern Link").triggered.connect(
                lambda _=False: change(sketchedit.dissolve))
            menu.addSeparator()

        # OK comes first, because the common thing to want after drawing a
        # run of lines is to stop.  It is only offered when a tool is
        # actually running - with nothing going on there is nothing to OK.
        if self.editor.busy:
            done = menu.addAction(icons.icon("finish", 16), "OK")
            done.setToolTip("Finish this tool and go back to selecting")
            done.triggered.connect(self.ok_sketch_tool)
            menu.addSeparator()

        project = menu.addAction(icons.icon("project_geometry", 16), "Project Geometry")
        project.setToolTip("Bring model edges onto this sketch plane")
        project.triggered.connect(self.project_geometry)
        menu.addAction(icons.icon("export_dxf", 16), "Export Sketch as DXF"
                       ).triggered.connect(self.export_sketch_dxf)
        # the same switch as the button on the status bar, and F7
        cut = menu.addAction(icons.icon("section", 16), "Slice Graphics")
        cut.setCheckable(True)
        cut.setChecked(self.slice_btn.isChecked())
        cut.setToolTip("Cut the part away in front of the sketch")
        cut.toggled.connect(self.slice_btn.setChecked)
        menu.addSeparator()
        menu.addAction(icons.icon("finish", 16),
                       "Finish Sketch").triggered.connect(self.finish_sketch)
        return menu

    def _spline_under_menu(self):
        """``(spline_eid, vertex_pid_or_None, uv)`` under the right-click."""
        editor = self.editor
        if not editor.active or editor.sketch is None:
            return None
        where = getattr(self.viewport, "_menu_pos", None)
        if where is None:
            return None
        uv = self.viewport.plane_point(where.x(), where.y())
        if uv is None:
            return None
        eid, pid = editor.pick(uv[0], uv[1])
        s = editor.sketch
        if pid is not None:
            for seid, ent in s.entities.items():
                if ent.kind == "spline" and pid in ent.points:
                    return (seid, pid, uv)
        if eid is not None and eid in s.entities and s.entities[eid].kind == "spline":
            return (eid, None, uv)
        return None

    def _pattern_under_menu(self):
        editor = self.editor
        where = getattr(self.viewport, "_menu_pos", None)
        if not editor.active or editor.sketch is None or where is None \
                or not editor.sketch.patterns:
            return None
        uv = self.viewport.plane_point(where.x(), where.y())
        if uv is None:
            return None
        from ..core import sketchedit
        eid, _pid = editor._curve_at(uv)
        return sketchedit.pattern_of(editor.sketch, eid) \
            if eid is not None else None

    def _badge_under_menu(self) -> Optional[int]:
        """The constraint symbol the right click was on, if any."""
        editor = self.editor
        if not editor.active or editor.sketch is None:
            return None
        where = getattr(self.viewport, "_menu_pos", None)
        if where is None:
            return None
        uv = self.viewport.plane_point(where.x(), where.y())
        return editor.pick_badge(uv[0], uv[1]) if uv is not None else None

    def _dimension_under_menu(self) -> Optional[int]:
        """The sketch dimension the right click was on, if any."""
        editor = self.editor
        if not editor.active or editor.sketch is None:
            return None
        where = getattr(self.viewport, "_menu_pos", None)
        if where is not None:
            uv = self.viewport.plane_point(where.x(), where.y())
            if uv is not None:
                cid = editor.pick_dimension(uv[0], uv[1])
                if cid is not None:
                    return cid
        picked = [c for c in editor.selected_dimensions
                  if c in editor.sketch.constraints]
        return picked[-1] if picked else None

    def ok_sketch_tool(self) -> None:
        """Finish the running sketch tool, from the right-click menu."""
        self.editor.ok()
        self._sync_tool_buttons()

    def set_sketch_tool(self, tool: str) -> None:
        if not self.editor.active:
            return
        self._clear_hovered_edge()
        from . import sketch_tools
        if tool in sketch_tools.FORMS:
            sketch_tools.open_tool(self, tool)
        else:
            self.editor.set_tool(tool)
        self._sync_tool_buttons()

    def _last_tool(self, button) -> None:
        """A tool's key: the plain one, or where Application Options says
        so the variant its button shows, the one last used.  Slots,
        polygons and splines share a button and are not the key's: with
        one of those in front it is the last rectangle or line."""
        from ..core import prefs as user_prefs
        kind = button.keys[0]
        if not user_prefs.prefs().keys_last_variant:
            self.set_sketch_tool(kind)
            return
        self.set_sketch_tool(next(
            (key for key in button.used if key.split("_")[0].rstrip("3")
             == kind), kind))

    def _show_constraints(self, on: bool) -> None:
        if not self.editor.active:
            return
        self.all_constraints_btn.setChecked(on)
        if not on:
            self.editor.hide_constraints()

    def _swap_slice(self) -> None:
        if self.editor.active:
            self.slice_btn.toggle()

    def _swap_driven(self) -> None:
        ed = self.editor
        s = ed.sketch
        picked = [c for c in ed.selected_dimensions
                  if s is not None and c in s.constraints]
        if not picked:
            self.status_message.setText("Pick the dimensions first.")
            return
        on = any(s.constraints[c].driving for c in picked)
        for c in picked:
            ed.set_driven(c, on)

    def _tool_button(self, tool: str) -> None:
        """A sketch tool's button: the tool, or, clicked while that tool is
        already up, back to Select, as Inventor's buttons do (GitHub #61)."""
        from . import sketch_tools
        if self.editor.active and tool in sketch_tools.FORMS:
            if sketch_tools.running(self) == tool:
                self.editor.form.end()
            else:
                sketch_tools.open_tool(self, tool)
            self._sync_tool_buttons()
            return
        if self.editor.active and self.editor.tool == tool:
            self.editor.set_tool("select")
            self.editor.tool_finished.emit()
            self._sync_tool_buttons()
            return
        self.set_sketch_tool(tool)

    def _constraint_button(self, kind: str) -> None:
        """A constraint's button: lit while it is the one being put on, and
        clicked again it is let go, as a tool's (GitHub #61)."""
        if self.editor.active and self.editor._pending_constraint == kind:
            self.editor.escape()
        else:
            self.editor.start_constraint(kind)
        self._sync_tool_buttons()

    def _sync_tool_buttons(self) -> None:
        armed = self.editor._pending_constraint if self.editor.active else None
        for key, btn in self.constraint_buttons.items():
            btn.setChecked(key == armed)
        # one button can stand for several tools, so work out each button's
        # state from every key that points at it rather than the last one
        lit: Dict[int, bool] = {}
        from . import sketch_tools
        form = sketch_tools.running(self) if self.editor.active else ""
        for key, btn in self.tool_buttons.items():
            on = self.editor.active and (self.editor.tool == key
                                         or form == key)
            lit[id(btn)] = lit.get(id(btn), False) or on
        for key, btn in self.tool_buttons.items():
            btn.setChecked(lit.get(id(btn), False))
        current = self.editor.tool if self.editor.active else ""
        for split in (self.rect_button, getattr(self, "line_button", None),
                      getattr(self, "circle_button", None),
                      getattr(self, "arc_button", None)):
            if split is not None and current in split.keys:
                split.set_current(current)

    def _set_snap(self, on: bool) -> None:
        self.editor.snap_grid = on

    DIM_DISPLAY_LABELS = (("value", "Value", "40 mm"),
                          ("name", "Name", "d2"),
                          ("expression", "Expression", "d0 * 2"),
                          ("both", "Name and Value", "d2 = 40 mm"))

    def _build_sketch_toggles(self, bar) -> None:
        """Inventor's sketch toggles, on the status bar while sketching.

        Show Grid, Snap to Grid, Show All Constraints, how dimensions read,
        and Slice Graphics, beside the sketch's own status.
        """
        holder = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 8, 0)
        row.setSpacing(1)

        def toggle(icon_name: str, tip: str, checked: bool, slot):
            button = QtWidgets.QToolButton(holder)
            button.setObjectName("QuickButton")
            button.setIcon(icons.icon(icon_name, 16))
            button.setIconSize(QtCore.QSize(16, 16))
            button.setToolTip(tip)
            button.setAutoRaise(True)
            button.setCheckable(True)
            button.setChecked(checked)
            button.setFixedSize(24, 20)
            button.toggled.connect(slot)
            row.addWidget(button)
            return button

        self.grid_btn = toggle("grid", "Show Grid", False,
                               self.editor.set_show_grid)
        self.snap_btn = toggle("point", "Snap to Grid", True, self._set_snap)
        self.all_constraints_btn = toggle(
            "c_fix", "Show All Constraints (F8); F9 hides them", False,
            self.editor.set_show_all_constraints)
        self.freedom_btn = toggle(
            "dof", "Show Degrees of Freedom: an arrow for every way the "
            "sketch can still move", False, self.editor.set_show_freedom)

        self.dim_display_btn = QtWidgets.QToolButton(holder)
        self.dim_display_btn.setObjectName("QuickButton")
        self.dim_display_btn.setIcon(icons.icon("dimension", 16))
        self.dim_display_btn.setIconSize(QtCore.QSize(16, 16))
        self.dim_display_btn.setFixedSize(30, 20)
        self.dim_display_btn.setToolTip("How dimensions read")
        self.dim_display_btn.setPopupMode(
            QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(self.dim_display_btn)
        group = QtGui.QActionGroup(menu)
        self._dim_display_actions = {}
        for key, label, example in self.DIM_DISPLAY_LABELS:
            action = menu.addAction("%s   (%s)" % (label, example))
            action.setCheckable(True)
            action.setChecked(key == "value")
            group.addAction(action)
            action.triggered.connect(
                lambda _=False, k=key: self.editor.set_dimension_display(k))
            self._dim_display_actions[key] = action
        self.dim_display_btn.setMenu(menu)
        row.addWidget(self.dim_display_btn)

        self.slice_btn = toggle("section", "Slice Graphics (F7): cut the part "
                                "away in front of the sketch", False,
                                self.set_slice_graphics)
        # On the left, under the start of the view, where a hand already is:
        # out at the right end of a wide screen they were a long way to go
        # for a toggle.  The message keeps the strip to the left of them,
        # and the rest of the bar's free space sits after them.
        bar.addWidget(holder, 0)
        filler = QtWidgets.QWidget()
        bar.addWidget(filler, 1)
        holder.setVisible(False)
        self.sketch_toggles = holder
        self._toggles_follow = _Follow(self.viewport, self._place_sketch_toggles)

    def _place_sketch_toggles(self) -> None:
        """Line the sketch toggles up with the left edge of the view."""
        message = self.status_message
        if not self.sketch_toggles.isVisible():
            message.setMinimumWidth(0)
            message.setMaximumWidth(16777215)
            return
        left = self.viewport.mapTo(self, QtCore.QPoint(0, 0)).x()
        width = max(120, left - 6)
        message.setMinimumWidth(width)
        message.setMaximumWidth(width)

    def set_slice_graphics(self, on: bool) -> None:
        """Cut the part away on the camera side of the sketch plane.

        A sketch on XZ through a cylinder then shows the cylinder halved,
        with the sketch on the cut.  The cut sits a hair in front of the
        plane, so the sketch on it is never cut away with it.
        """
        vp = self.viewport
        if not on or not self.editor.active or self.editor.sketch is None:
            vp.set_clip("slice", None)
            return
        plane = self.editor.sketch.plane
        # a sketch is looked at from the side its normal points to, so that
        # is the side cut away, wherever the view has been turned since
        keep = tuple(-c for c in plane.normal)
        hair = max(1e-3, self._picker_size() * 1e-4)
        origin = tuple(plane.origin[i] - keep[i] * hair for i in range(3))
        vp.set_clip("slice", (origin, keep))

    def _on_sketch_changed(self) -> None:
        self.document.modified = True
        self._update_title()

    # ============================================================ inspection

    # ------------------------------------------------------ profile picking

    def set_profile_pick(self, dialog) -> None:
        """Turn viewport profile picking on for a dialog, or off entirely."""
        self._profile_dialog = dialog
        if dialog is None:
            self.viewport.hide_profiles()
            self._profile_regions = []
            self.set_pick_mode(None)
            if self.status_message.text() == getattr(self, "_region_hint",
                                                     None):
                self.status_message.setText("")
            self.viewport.redraw()
            return

        # Only profiles are selectable while picking them. Otherwise the
        # preview solid sits over its own profile and you cannot click the
        # region again to drop it.
        self.viewport.set_selection_mode("none")
        self.refresh_profile_overlay()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Click the closed regions to use. Click one again to drop it.")
        self._region_hint = self.status_message.text()

    def select_all_profiles(self) -> int:
        """Give the open feature every available region.

        A shortcut for scripting and for the common case of a sketch that
        holds exactly the profile you meant - the dialog itself still starts
        blank and proposes nothing.
        """
        dialog = self._active_dialog
        if dialog is None or not hasattr(dialog, "profiles"):
            return 0
        for region in self.available_regions():
            if not dialog.feature.profiles.contains(region["sketch_id"],
                                                    region["centre"]):
                dialog.on_profile_clicked(region["sketch_id"],
                                          region["centre"])
        return len(dialog.feature.profiles)

    def available_regions(self) -> List[Dict[str, Any]]:
        """The closed regions on offer to the feature being made.

        Those of the sketches in sight, and of whichever sketches that
        feature already uses. Opening an Extrude used to put every sketch
        in the part back on screen, the ones tucked away under the
        features that used them included, so a tidy view became a pile of
        old outlines; what was hidden now stays hidden. The feature's own
        sketches are always there, or editing it could not show its
        profile.
        """
        from ..core.features import BuildContext, collect_regions

        own = set()
        dialog = self._profile_dialog or self._active_dialog
        feature = getattr(dialog, "feature", None)
        profiles = getattr(feature, "profiles", None)
        if profiles is not None:
            own.update(profiles.sketch_ids())
        if getattr(feature, "sketch_id", 0):
            own.add(feature.sketch_id)

        def in_sight(sketch_id: int) -> bool:
            if sketch_id in own:
                return True
            sketch_feature = self.document.feature(sketch_id)
            if sketch_feature is not None and sketch_feature.suppressed:
                return False
            return not self.browser.is_sketch_hidden(sketch_id,
                                                     self.document)

        ctx = BuildContext(self.document.parameter_scope())
        ctx.sketches = {sid: sketch for sid, sketch
                        in self.document.all_sketches().items()
                        if in_sight(sid)}
        return collect_regions(ctx)

    def refresh_profile_overlay(self) -> None:
        if self._profile_dialog is None:
            return
        self.viewport.set_selection_mode("none")
        self._profile_regions = self.available_regions()
        selection = self._profile_dialog.feature.profiles
        chosen = [i for i, region in enumerate(self._profile_regions)
                  if selection.contains(region["sketch_id"], region["centre"])]
        self.viewport.show_profiles(self._profile_regions, chosen)

    def _on_profile_selection(self) -> bool:
        """Route a viewport click to the dialog waiting for profiles."""
        if self._profile_dialog is None:
            return False
        picked = [i for i in self.viewport.picked_profiles()
                  if i < len(self._profile_regions)]
        if not picked:
            return False

        # Every click toggles, so profiles build up without holding Ctrl -
        # and the viewport selection is dropped straight away so the next
        # click starts clean.
        self.viewport.clear_selection()
        for index in picked:
            region = self._profile_regions[index]
            self._profile_dialog.on_profile_clicked(region["sketch_id"],
                                                    region["centre"])
        return True

    # -- sketch curves, picked for a path ------------------------------------

    def set_curve_pick(self, dialog) -> None:
        """Offer the sketches' curves to click, for a dialog wanting a
        path; or stop.  Every curve of every sketch in sight before the
        feature, so a path can run through sketches on several planes."""
        self._curve_dialog = dialog
        if dialog is None:
            self.viewport.hide_curves()
            self._curves = []
            self.viewport.redraw()
            return
        self.viewport.set_selection_mode("none")
        self.refresh_curve_overlay()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Click the curves of the path, in any order; they must join end "
            "to end. Click one again to drop it.")

    def available_curves(self) -> List[Dict[str, Any]]:
        from ..core import kernel as core_kernel
        dialog = getattr(self, "_curve_dialog", None)
        feature = getattr(dialog, "feature", None)
        mine = {sid for sid, _e in (getattr(feature, "path", None) or [])}
        before = self.document.index_of(feature.id) if feature is not None \
            and self.document.feature(feature.id) is not None else None
        out = []
        for sid, sketch in self.document.all_sketches().items():
            sketch_feature = self.document.feature(sid)
            if sketch_feature is None or sketch_feature.suppressed:
                continue
            if before is not None and self.document.index_of(sid) >= before:
                continue
            if sid not in mine and self.browser.is_sketch_hidden(
                    sid, self.document):
                continue
            for eid, entity in sketch.entities.items():
                if entity.kind not in ("line", "arc", "circle", "spline",
                                       "ellipse"):
                    continue
                edge = core_kernel._sketch_edge(sketch, eid)
                if edge is not None:
                    out.append({"sketch_id": sid, "entity_id": eid,
                                "edge": edge})
        from ..core import sketch3d
        for held in self.document.curve_features():
            if held.suppressed or (before is not None
                                   and self.document.index_of(held.id)
                                   >= before):
                continue
            if held.id not in mine and self.browser.is_sketch_hidden(
                    held.id, self.document):
                continue
            out += [{"sketch_id": held.id, "entity_id": s["id"],
                     "edge": sketch3d.edge_of(s)} for s in held.solved]
        return out

    def refresh_curve_overlay(self) -> None:
        dialog = getattr(self, "_curve_dialog", None)
        if dialog is None:
            return
        self._curves = self.available_curves()
        taken = [[sid, eid] for sid, eid in dialog.feature.path]
        chosen = [i for i, c in enumerate(self._curves)
                  if [c["sketch_id"], c["entity_id"]] in taken]
        self.viewport.show_curves(self._curves, chosen)

    def _on_curve_selection(self) -> bool:
        dialog = getattr(self, "_curve_dialog", None)
        if dialog is None:
            return False
        picked = [i for i in self.viewport.picked_curves()
                  if i < len(self._curves)]
        if not picked:
            return False
        self.viewport.clear_selection()
        for index in picked:
            curve = self._curves[index]
            dialog.on_curve_clicked(curve["sketch_id"], curve["entity_id"])
        self.refresh_curve_overlay()
        return True

    def set_pick_mode(self, mode: Optional[str]) -> None:
        # faces are the resting state: hovering the model highlights the flat
        # faces you can sketch on rather than the body as a whole
        self.viewport.set_selection_mode(mode or "face")
        if mode is None:
            self.viewport.clear_selection()

    def _sync_construction_btn(self, on: bool = None) -> None:
        button = getattr(self, "construction_btn", None)
        if button is not None:
            button.blockSignals(True)
            button.setChecked(bool(self.editor.construction))
            button.blockSignals(False)

    def _work_menu(self, button, kind: str, starter) -> None:
        """Inventor's list of ways to make a plane, axis or point, on the
        button's arrow (GitHub #59); the click itself is unchanged."""
        from .work_options import option_menu
        button.setMenu(option_menu(self, kind, starter))
        button.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)

    def _part_work_option(self, kind: str, mode: str) -> None:
        if not mode:
            # the button's own way: the picks say which
            {"plane": self.start_work_plane, "axis": self.start_work_axis,
             "point": lambda: self.work_pick.start("point", "on_point")
             }[kind]()
            return
        if kind == "plane" and mode == "offset":
            self.start_work_plane()
            return
        self.work_pick.start(kind, mode)

    def _asm_work_option(self, kind: str, mode: str) -> None:
        ui = self.assembly_ui
        ui.start_work_tool(kind, "" if mode == "offset" else mode)

    def _on_viewport_selection(self) -> None:
        if self._section_picked():
            return
        # an option off a work feature's menu, picking (GitHub #59)
        if self.in_part and self.work_pick.on_selection():
            return
        # a panel that asked for a pick in the view (a generator's hole)
        picker = getattr(self, "view_picker", None)
        if picker is not None:
            picker()
            return
        convert = getattr(self, "convert_dialog", None)
        if convert is not None and convert.isVisible():
            faces = self.viewport.selected_faces()
            if faces:
                convert.take_face(faces[0])
            return
        if self.measure_dialog is not None:
            # while Measure is open a pick is a measurement, whatever else
            # is going on
            self.measure_dialog.on_selection()
            return
        if self.in_cam:
            self.cam_ui.on_selection()
            return
        if self.comments.on_selection():
            return
        if self.in_assembly and self.asm_sketch.on_selection():
            return
        if self.in_assembly and self.asm_sketch.editing:
            # sketching in the assembly: Project Geometry takes the edges
            # of the components where they sit, as plain lines
            if self.editor.tool == "project":
                made = 0
                for _oid, shape in self.viewport.selected_component_shapes():
                    made += self.editor.project_one(shape)
                self.viewport.clear_selection()
                if made:
                    self.status_message.setText(
                        "Projected %d edge(s). Keep clicking, or Esc to "
                        "finish." % made)
            return
        if self.in_assembly:
            self.assembly_ui.on_selection()
            return
        if self.model_annotate.on_selection():
            return
        if self._on_curve_selection():
            return
        if self._on_profile_selection():
            return
        if self._pending_plane_pick:
            datum = self.viewport.picked_plane()
            if datum is not None:
                self._pending_plane_pick = False
                self.viewport.hide_plane_picker()
                self.set_pick_mode(None)
                self.start_sketch_on_plane(datum)
                return

            faces = self.viewport.selected_faces()
            if faces:
                self.sketch_on_face(faces[0])
            return

        if self._active_dialog is not None:
            self._active_dialog.on_selection()
        elif self._mark_makers():
            pass
        elif (self.in_part and not self.editor.active
              and not self.viewport.selected_shapes()
              and self.browser.selectedItems()):
            # a click on nothing, no command running: what was picked in
            # the tree is let go, and the faces it lit up with it
            self.browser.clearSelection()

    def _mark_makers(self) -> bool:
        """With no command running, the feature that made each face picked
        on the part marked in the tree, as SolidWorks does.  Only the face
        stays lit: the rest of what the feature made is not.  A setting,
        off as it comes."""
        if not self.in_part or self.editor.active or self.document is None:
            return False
        from ..core import prefs as user_prefs
        if not user_prefs.prefs().click_marks_feature:
            return False
        faces = self.viewport.selected_faces()
        makers = []
        for face in faces:
            try:
                fid = self.document.feature_owning(face)
            except Exception:                           # noqa: BLE001
                fid = None
            if fid is not None and fid not in makers:
                makers.append(fid)
        if not faces:
            return False
        if self.browser.selectedItems():
            self.browser.clearSelection()
        if makers:
            self.browser.select_features(makers, show=True)
        return True

    def open_measure(self) -> None:
        """Measure, the Inventor way: two picks (M)."""
        if self.measure_dialog is None:
            self.measure_dialog = MeasureDialog(self, self)
            self._position_dialog(self.measure_dialog)
        self.measure_dialog.show()
        self.measure_dialog.raise_()

    def show_bom(self) -> None:
        """The assembly's Bill of Materials, Model Data and Parts Only."""
        from .bom_ui import BomDialog

        if self.assembly is None:
            return
        dialog = BomDialog(self, self.assembly, self.session,
                           getattr(self.assembly, "library", None))
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self._update_title()
            self.status_message.setStyleSheet("")
            self.status_message.setText("Bill of Materials updated.")

    def write_datasheet(self, path: str = "") -> str:
        """A one page datasheet of the part or assembly on screen: a PDF,
        or an HTML page with its picture beside it."""
        from ..core import datasheet
        doc = self.active_document
        if doc is None or getattr(doc, "shape", None) is None                 or self.in_drawing:
            self.status_message.setText("A datasheet is of a part or an "
                                        "assembly with a body.")
            return ""
        if not path:
            stem = os.path.splitext(os.path.basename(
                getattr(doc, "path", "") or "Datasheet"))[0]
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Datasheet", os.path.join(
                    self.project_folder(), stem + " datasheet.pdf"),
                "PDF (*.pdf);;Web page (*.html)")
        if not path:
            return ""
        folder = os.path.dirname(os.path.abspath(path))
        stem = os.path.splitext(os.path.basename(path))[0]
        picture = os.path.join(folder, stem + ".png")
        # the model on white, without the cube, the buttons and the axes
        # in the corner; the plain screen grab if that cannot be had
        try:
            vp = self.viewport
            ok = vp.render_image(picture, 1400, 1000, shadows=False,
                                 white=True, edges=True)
            if not ok:
                ok = vp.grab_image(picture)
            if not ok:
                picture = ""
        except Exception:
            picture = ""
        library = getattr(doc, "library", None)
        company = ""
        try:
            from ..core import prefs as _prefs
            company = str(getattr(_prefs.load(), "company", "") or "")
        except Exception:
            pass
        if path.lower().endswith(".html"):
            datasheet.write(doc, path, picture, library, company)
        else:
            text = datasheet.build_html(doc, picture, library, company)
            page = QtGui.QTextDocument()
            page.setBaseUrl(QtCore.QUrl.fromLocalFile(folder + os.sep))
            page.setHtml(text)
            writer = QtGui.QPdfWriter(path)
            writer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
            writer.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
            writer.setResolution(150)
            # laid out as an A4 at the screen's 96 to the inch, which is
            # what the HTML's points mean, then scaled up to the PDF's
            # resolution: laid out at 150 the text came out tiny
            a4 = QtCore.QSizeF(210.0 / 25.4 * 96.0, 297.0 / 25.4 * 96.0)
            page.setPageSize(a4)
            # 18 mm round the page; Qt's rich text has no CSS margins
            page.setDocumentMargin(18.0 / 25.4 * 96.0)
            painter = QtGui.QPainter(writer)
            k = writer.width() / a4.width()
            painter.scale(k, k)
            pages = max(1, page.pageCount())
            for i in range(pages):
                if i:
                    writer.newPage()
                painter.save()
                painter.translate(0, -i * a4.height())
                page.drawContents(painter, QtCore.QRectF(
                    0, i * a4.height(), a4.width(), a4.height()))
                painter.restore()
            painter.end()
            if picture and os.path.exists(picture):
                try:
                    os.remove(picture)
                except OSError:
                    pass
        self.status_message.setText("Datasheet written: %s" % path)
        return path

    def recognize_threads(self):
        """An imported body's modelled threads, turned into Thread
        features."""
        from .thread_ui import RecognizeThreads
        if not self.in_part or not self.document.bodies:
            self.status_message.setText("There is no body to read threads "
                                        "from")
            return None
        dialog = RecognizeThreads(self)
        dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self._thread_reader = dialog
        dialog.show()
        return dialog

    def show_relationships(self, of=None):
        """Parents and children of a feature or parameter, and what
        changing it would do."""
        from .assistant_ui import Relationships
        if not self.in_part:
            return None
        held = getattr(self, "_relationships", None)
        if held is not None:
            held.close()
        dialog = Relationships(self, self.document, of)
        dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        dialog.destroyed.connect(
            lambda: setattr(self, "_relationships", None))
        self._relationships = dialog
        dialog.show()
        return dialog

    def show_design_assistant(self):
        """What the file on screen uses, and what uses it."""
        from .assistant_ui import DesignAssistant
        doc = self.active_document
        path = getattr(doc, "path", "") or ""
        dialog = DesignAssistant(self, path,
                                 doc if self.in_part else None)
        dialog.show()
        self._assistant = dialog
        return dialog

    def show_properties(self) -> None:
        """icProperties: what a document says about itself, its units, and
        its mass, volume and bounding box, in a window of their own.

        These used to sit permanently under the tree taking a third of it,
        for numbers nobody watches continuously.  Material and appearance,
        which people do change often, moved to the top strip instead.
        """
        if getattr(self, "properties_window", None) is None:
            window = QtWidgets.QDialog(self)
            window.setWindowTitle("icProperties")
            window.setMinimumWidth(320)
            layout = QtWidgets.QVBoxLayout(window)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            # what the document is called and who drew it, above what it
            # happens to weigh: the first is typed, the second is measured
            self.doc_properties = DocumentProperties(window)
            self.doc_properties.changed.connect(self._title_changed)
            self.doc_properties.units_requested.connect(self.change_units)
            layout.addWidget(self.doc_properties)
            layout.addWidget(self.properties)
            # a window manager may give a dialog no close box of its own
            # (GitHub #9), so it carries one; Esc closes it too
            buttons = QtWidgets.QDialogButtonBox(
                QtWidgets.QDialogButtonBox.Close, window)
            buttons.rejected.connect(window.close)
            buttons.setContentsMargins(8, 8, 8, 8)
            layout.addWidget(buttons)
            # it was explicitly hidden so it would not draw over the
            # window with no layout to hold it, and an explicit hide
            # survives being re-parented
            self.properties.show()
            self.properties_window = window
        # on a sheet the active document is an empty part behind it, and
        # what was typed went there and was lost
        document = self.drawing if self.in_drawing else self.active_document
        self.doc_properties.update_from(document)
        self.properties.update_from(document)
        self.properties_window.show()
        self.properties_window.raise_()

    def fix_sketch_conflict(self) -> None:
        if self.editor.active and self.editor.fix_conflict():
            self.viewport.redraw()

    def _show_sketch_status(self, text: str) -> None:
        """The sketch's degrees of freedom, in the colours its lines take."""
        state = self.editor.status_state() if text else ""
        fix = self.editor.conflict_fix_text() if state == "conflict" else ""
        self.status_fix.setVisible(bool(fix))
        if fix:
            self.status_fix.setText(fix)
            self.status_fix.setToolTip(
                "The newest of the conflicting constraints, made driven if "
                "it is a dimension, or removed. Ctrl+Z puts it back.")
        self.status_sketch.setText(text)
        self.status_sketch.setProperty("state", state)
        colour = {"full": C.sketch_line, "free": C.sketch_free,
                  "conflict": C.error}.get(state)
        if colour is None:
            self.status_sketch.setStyleSheet("")
            return
        self.status_sketch.setStyleSheet(
            "QLabel#sketchFreedom { color: %s; border: 1px solid %s;"
            " border-radius: 9px; padding: 1px 10px; margin-right: 8px;"
            " font-weight: bold; }" % (colour, colour))

    def show_about(self) -> None:
        """About InventCraft: the version, where people look for it."""
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("About %s" % APP_NAME)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setContentsMargins(24, 20, 24, 16)
        title = QtWidgets.QLabel(
            "<b style='font-size:16pt'>%s</b><br>Version %s"
            % (APP_NAME, __version__), dialog)
        layout.addWidget(title)
        about = QtWidgets.QLabel(
            "Parametric 3D CAD, free and open source under the MIT "
            "licence.<br><br>"
            "<a href='https://ic.iiteg.com'>ic.iiteg.com</a><br>"
            "<a href='https://github.com/Artis-98/inventcraft'>"
            "github.com/Artis-98/inventcraft</a>", dialog)
        about.setOpenExternalLinks(True)
        about.setWordWrap(True)
        layout.addWidget(about)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Close, dialog)
        copy = buttons.addButton(
            "Copy Version", QtWidgets.QDialogButtonBox.ActionRole)
        details = "%s %s, %s" % (APP_NAME, __version__, sys.platform)
        copy.clicked.connect(
            lambda: QtWidgets.QApplication.clipboard().setText(details))
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self.about_dialog = dialog
        dialog.exec()

    def move_file(self) -> None:
        """Another name or folder for this part's file."""
        from . import filemove_ui
        filemove_ui.ask(self, self.document.path)

    def open_file_location(self, path: str) -> None:
        """Show a document's file in Explorer, selected."""
        if not path or not os.path.exists(path):
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "It has no file yet: save it first.")
            return
        self._reveal(os.path.normpath(os.path.abspath(path)))

    def _reveal(self, path: str) -> None:
        if sys.platform == "win32":
            import subprocess
            subprocess.Popen(["explorer", "/select,", path])
        else:
            from .desktop import open_folder
            open_folder(path)

    def _title_changed(self) -> None:
        """A document property was edited, so the tab is out of date."""
        self.refresh_tabs()
        if self.in_drawing:
            self.drawing_ui.canvas.update()     # its title block shows it

    def edit_parameters(self) -> None:
        components = None
        if self.in_assembly and self.assembly is not None:
            # every part's parameters, by part number, under the
            # assembly's own: read from the files, opened only to change
            from ..core.assembly_params import AssemblyParameters
            components = AssemblyParameters(
                self.assembly, self._component_for_reading,
                self._in_place_document)
        dialog = ParametersDialog(self.active_document, self,
                                  components=components)
        dialog.parts_changed.connect(self._parts_changed_from_assembly)
        dialog.changed.connect(lambda: self.rebuild(keep_camera=True))
        dialog.exec()
        self.rebuild(keep_camera=True)

    def customize(self) -> None:
        """Manage, Customize: the model on sliders and lists."""
        from .customize_ui import show
        show(self, self.active_document)

    def _component_for_reading(self, path: str):
        """A part to list the parameters of, built only if already open.

        What is open, in place or in a tab, is what the assembly shows and
        so what the table must show.  Anything else is read from its file
        without building it, and kept until the file changes.
        """
        from ..core.assembly_params import load_unbuilt

        key = os.path.normcase(os.path.abspath(path))
        held = self._in_place_docs.get(key)
        if held is not None:
            return held
        entry = self.session.by_path(path)
        if entry is not None:
            return entry.document
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            return None
        cache = self.__dict__.setdefault("_parameter_reads", {})
        hit = cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        document = load_unbuilt(path)
        cache[key] = (stamp, document)
        return document

    def _parts_changed_from_assembly(self, documents) -> None:
        """Parts the assembly's table changed: build them, show them.

        They are held where edit in place holds its parts, so the assembly
        sees them live through the shape provider, and they are saved when
        the assembly is.
        """
        for document in documents:
            try:
                document.rebuild()
            except Exception:
                continue
            entry = self.session.by_document(document)
            if entry is not None:
                entry.note_change()
        if documents:
            self.refresh_tabs()

    def _save_components(self, documents=None) -> List[str]:
        """Save the parts changed through an assembly, with the assembly.

        A part edited in place, or given new parameter values from the
        assembly's table, is held open with its changes; saving the
        assembly is when those are kept, as Inventor does.  ``documents``:
        only these.
        """
        self._look_at_held()
        saved = []
        for document in list(self._in_place_docs.values()
                             if documents is None else documents):
            if not getattr(document, "modified", False):
                continue
            path = getattr(document, "path", "")
            if not path or document is self.assembly:
                continue
            if self._written_since(document, path) \
                    and QtWidgets.QMessageBox.question(
                        self, APP_NAME,
                        "%s was saved somewhere else after it was changed in "
                        "the assembly. Save over it?"
                        % os.path.basename(path),
                        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                        QtWidgets.QMessageBox.No) \
                    != QtWidgets.QMessageBox.Yes:
                continue
            try:
                document.save(path, thumbnail=getattr(document, "thumbnail",
                                                      None))
            except Exception as exc:
                QtWidgets.QMessageBox.warning(
                    self, "Save", "%s could not be saved: %s"
                    % (os.path.basename(path), exc))
                continue
            document.held_stamp = self._stamp(path)
            saved.append(os.path.basename(path))
        return saved

    # ------------------------------------------------------- section view

    # half, quarter or three quarter, and the first of its two cuts while
    # the second is picked and placed
    _section_kind = "half"
    _section_first = None

    def _toggle_section(self, on: bool) -> None:
        """Section View: pick a flat face or a plane, then cut there.

        Pressed again, the section goes.  While on, the button stays lit.
        """
        if not on:
            self._end_section(keep=False)
            return
        self._section_first = None
        self._pick_section()

    def _pick_section(self) -> None:
        """Wait for the plane of a cut: the only one, or the next one."""
        self._section = None
        self._section_pick = True
        # the planes are offered to click, as for a new sketch
        planes = (self.document.planes if not self.in_assembly
                  and hasattr(self.document, "planes")
                  else dict(STANDARD_PLANES))
        self.viewport.show_plane_picker(planes, self._picker_size())
        self.set_pick_mode("face")
        vp = self.viewport
        if getattr(vp.grabber, "__name__", "") != "_section_grab":
            self._section_prev_grabber = vp.grabber
            vp.grabber = self._section_grab
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Section View: press on a flat face and drag into the part, or "
            "click a face or a plane. Esc to stop.")

    def _section_grab(self, x: int, y: int):
        """Press on a flat face while Section View waits, and drag: the
        cut starts at the face and follows the drag into the part, all in
        one go."""
        prev = getattr(self, "_section_prev_grabber", None)
        if not getattr(self, "_section_pick", False):
            return prev(x, y) if prev is not None else None
        from ..core.features import plane_from_face
        vp = self.viewport
        ctx = vp.context
        face = None
        try:
            vp.context.MoveTo(*vp._px(x, y), vp.view, False)
            if ctx.HasDetected() and ctx.HasDetectedShape():
                from OCP.TopAbs import TopAbs_FACE
                from OCP.TopoDS import TopoDS
                found = ctx.DetectedShape()
                if found.ShapeType() == TopAbs_FACE:
                    face = TopoDS.Face_s(found)
        except Exception:                               # noqa: BLE001
            face = None
        plane = plane_from_face(face) if face is not None else None
        if plane is None:
            return prev(x, y) if prev is not None else None
        self._start_section(plane)
        self._section_drag_pressed()
        # measured from the spot pressed, along the way the cut moves: the
        # cut stays under the cursor rather than jumping to it
        _o, _n = self._section_frame()
        keep = self._carry_direction(self._section["keep"])
        spot = vp.plane_hit(x, y, _o, _n) or _o
        vp.begin_axis_drag(spot, keep)
        start = vp.axis_distance(x, y) or 0.0
        win = self

        class _Drag:
            def move(self, mx, my):
                d = vp.axis_distance(mx, my)
                if d is not None:
                    win._section_drag_moved(d - start)

            def finish(self):
                vp.end_axis_drag()
                win._section_dragging = False
        return _Drag()

    def section_busy(self) -> bool:
        """Whether Section View is waiting for a face or being placed."""
        bar = getattr(self, "section_bar", None)
        return bool(getattr(self, "_section_pick", False)
                    or (bar is not None and bar.isVisible()))

    def _section_picked(self) -> bool:
        """A click while Section View waits for its plane.  True if used."""
        if not getattr(self, "_section_pick", False):
            return False
        from ..core.features import plane_from_face
        vp = self.viewport
        plane = None
        datum = vp.picked_plane()
        if datum is not None:
            planes = (self.document.planes if hasattr(self.document, "planes")
                      else STANDARD_PLANES)
            plane = planes.get(datum) or STANDARD_PLANES.get(datum)
        else:
            faces = list(vp.selected_faces())
            if not faces and self.in_assembly:
                faces = [s for _o, s in vp.selected_component_shapes()]
            for face in faces:
                plane = plane_from_face(face)
                if plane is not None:
                    break
            if faces and plane is None:
                self.status_message.setText(
                    "Section View: that face is curved. Pick a flat face or "
                    "a plane.")
                vp.clear_selection()
                return True
        if plane is None:
            return True
        self._start_section(plane)
        return True

    def _start_section(self, plane) -> None:
        """The cut put at a plane picked, and its toolbar shown."""
        vp = self.viewport
        self._section_pick = False
        vp.hide_plane_picker()
        self.set_pick_mode(None)
        # the camera side is what goes, so what is kept is the far side
        d = vp.looking()
        n = plane.normal
        keep = n if sum(n[i] * d[i] for i in range(3)) > 0 else tuple(
            -c for c in n)
        self._section = {"plane": plane, "keep": keep,
                         "kind": self._section_kind}
        if self._section_first is not None:
            self._section["second"] = self._section_first
        # picked in what is on screen now, so nothing to carry
        self._section_carry = None
        bar = self._section_toolbar()
        bar.offset, bar.angle, bar.flipped = 0.0, 0.0, False
        bar.move_button.setChecked(True)
        bar.set_offset(0.0)
        geo = self.viewport.geometry()
        bar.adjustSize()
        bar.move(self.viewport.mapToGlobal(QtCore.QPoint(
            (geo.width() - bar.width()) // 2, 14)))
        bar.show()
        vp.section_drag = True
        self._apply_section()
        self.status_message.setText(
            "Section View: drag in the view to move the cut, or type it. "
            "OK to keep it.")

    def _section_toolbar(self):
        bar = getattr(self, "section_bar", None)
        if bar is None:
            from .panels import SectionBar
            bar = self.section_bar = SectionBar(self)
            bar.changed.connect(self._apply_section)
            bar.accepted.connect(self._section_ok)
            bar.rejected.connect(lambda: self._end_section(keep=False))
        return bar

    def _section_ok(self) -> None:
        """OK: a quarter or three quarter section has a second plane to
        pick; anything else is done."""
        section = self._section
        if (section is None or section["kind"] == "half"
                or section.get("second") is not None):
            self._end_section(keep=True)
            return
        self._section_first = section_ui.live(self)
        self._end_section(keep=True)
        self._pick_section()
        self.status_message.setText(
            "Section View: now pick the second plane. Esc to stop.")

    def _section_frame(self):
        """Where the cut is now: (origin, the normal of what is kept)."""
        origin, n = sections.frame(section_ui.live(self))
        return self._carry_point(origin), self._carry_direction(n)

    # A section is made in the frame of the document it was made in.
    # Editing a component in place shows that component in its own frame,
    # with the assembly moved round it, so the cut is carried the same way
    # and stays where it was set in the assembly, rather than cutting the
    # part at the assembly's numbers in the part's frame.
    def _carry_point(self, p):
        carry = getattr(self, "_section_carry", None)
        if carry is None:
            return tuple(p)
        from OCP.gp import gp_Pnt
        q = gp_Pnt(*p).Transformed(carry)
        return (q.X(), q.Y(), q.Z())

    def _carry_direction(self, d):
        carry = getattr(self, "_section_carry", None)
        if carry is None:
            return tuple(d)
        from OCP.gp import gp_Dir
        q = gp_Dir(*d).Transformed(carry)
        return (q.X(), q.Y(), q.Z())

    def _carry_section(self, trsf) -> None:
        """Move the section's frame by ``trsf`` on top of where it is."""
        carry = getattr(self, "_section_carry", None)
        self._section_carry = (trsf if carry is None
                               else trsf.Multiplied(carry))
        if getattr(self, "_section", None) is not None:
            self._apply_section()

    def _stash_section(self, entry) -> None:
        """Keep the open document's section with its tab, as it leaves."""
        if getattr(self, "_section_pick", False):
            self._end_section(keep=False)
        bar = getattr(self, "section_bar", None)
        if bar is not None and bar.isVisible():
            self._end_section(keep=True)
        if entry is None:
            return
        if getattr(self, "_section", None) is None:
            entry.section = None
            return
        entry.section = {"section": dict(self._section),
                         "offset": bar.offset, "angle": bar.angle,
                         "flipped": bar.flipped,
                         "carry": getattr(self, "_section_carry", None)}

    def _restore_section(self, entry) -> None:
        """The section a tab had when it was left, or none."""
        state = getattr(entry, "section", None) if entry is not None else None
        self.section_btn.blockSignals(True)
        self.section_btn.setChecked(state is not None)
        self.section_btn.blockSignals(False)
        if state is None:
            self._section = None
            self._section_carry = None
            self.viewport.set_clip("section", None)
            return
        bar = self._section_toolbar()
        bar.offset, bar.angle = state["offset"], state["angle"]
        bar.flipped = state["flipped"]
        bar.set_offset(bar.offset)
        self._section = dict(state["section"])
        self._section_carry = state["carry"]
        self._apply_section()

    def _apply_section(self) -> None:
        if getattr(self, "_section", None) is None:
            return
        origin, n = self._section_frame()
        vp = self.viewport
        second = self._section.get("second")
        if second is not None:
            o, m = sections.frame(second)
            second = (self._carry_point(o), self._carry_direction(m))
        vp.set_clip("section", (origin, n), second=second,
                    corner=self._section.get("kind") == "three_quarter")
        # the cut's own sheet while it is being placed
        vp.remove_drawn(getattr(self, "_section_drawn", []))
        self._section_drawn = []
        if self.section_bar.isVisible():
            from ..core.sketch import SketchPlane
            with vp.collecting() as drawn:
                vp.draw_plane(SketchPlane(origin, n, _perpendicular(n)),
                              self._picker_size() * 0.8, C.accent,
                              transparency=0.85)
            self._section_drawn = drawn
        vp.redraw()

    def _section_drag_pressed(self) -> None:
        if getattr(self, "_section", None) is None:
            return
        if self.section_bar.rotating:
            return
        origin, _n = self._section_frame()
        keep = self._carry_direction(self._section["keep"])
        self._section_drag_from = self.section_bar.offset
        self._section_dragging = True
        self.viewport.begin_axis_drag(origin, keep)

    def _section_drag_moved(self, distance: float) -> None:
        if not getattr(self, "_section_dragging", False):
            return
        self.section_bar.set_offset(self._section_drag_from + distance)
        self._apply_section()

    def _section_drag_finished(self, distance: float) -> None:
        if not getattr(self, "_section_dragging", False):
            return
        self._section_dragging = False
        self._section_drag_moved(distance)

    def _end_section(self, keep: bool) -> None:
        """OK keeps the cut and puts the toolbar away; Cancel removes it."""
        vp = self.viewport
        if getattr(vp.grabber, "__name__", "") == "_section_grab":
            vp.grabber = getattr(self, "_section_prev_grabber", None)
        self._section_pick = False
        vp.section_drag = False
        vp.remove_drawn(getattr(self, "_section_drawn", []))
        self._section_drawn = []
        bar = getattr(self, "section_bar", None)
        if bar is not None:
            bar.hide()
        if vp.plane_picker_active:
            vp.hide_plane_picker()
            self.set_pick_mode(None)
        if not keep:
            self._section = self._section_first = None
            self._section_kind = "half"
            vp.set_clip("section", None)
            if self.section_btn.isChecked():
                self.section_btn.blockSignals(True)
                self.section_btn.setChecked(False)
                self.section_btn.blockSignals(False)
            self.status_message.setText("")
        else:
            self.status_message.setText(
                "Section View is on. Click the button again to take it off.")
        vp.redraw()

    # ============================================================ edit stack

    def undo(self) -> None:
        # with Hole's window open, the last click that placed one; the Hole
        # itself is a step only once it is OK
        taken = getattr(self._active_dialog, "undo_click", None)
        if taken is not None and not self.editor.active:
            self.status_message.setText(
                "Undo" if taken() else "Nothing left to undo in this window.")
            return
        # inside a sketch, undo steps back through sketch edits; it should
        # never throw you out of the sketch you are working in,
        # nor change the drawing or the assembly it is drawn in under it
        if self.editor.active:
            if self.editor.undo():
                self.status_message.setStyleSheet("")
                self.status_message.setText("Undo (sketch)")
            else:
                self.status_message.setText("Nothing left to undo in this sketch.")
            return
        if self.in_drawing:
            if self.drawing_ui._placer is not None:
                self.drawing_ui.end_placement()
            if self.drawing.undo():
                self.drawing_ui.rebuild()
                self.status_message.setText("Undo")
            return
        if self.in_cam:
            if self.cam.undo():
                self.cam_ui.rebuild()
                self.status_message.setText("Undo")
            return
        if self.in_assembly:
            if self.assembly.undo():
                self.assembly_ui.tools.combined.follow(self.assembly)
                self.assembly_ui.rebuild()
                self._simulations_changed()
                self.status_message.setText("Undo")
            return
        if self.document.undo():
            self.rebuild()
            self._sync_sheet_tab()
            self.status_message.setText("Undo")

    def redo(self) -> None:
        if self.editor.active:
            if self.editor.redo():
                self.status_message.setText("Redo (sketch)")
            return
        if self.in_drawing:
            if self.drawing.redo():
                self.drawing_ui.rebuild()
                self.status_message.setText("Redo")
            return
        if self.in_cam:
            if self.cam.redo():
                self.cam_ui.rebuild()
                self.status_message.setText("Redo")
            return
        if self.in_assembly:
            if self.assembly.redo():
                self.assembly_ui.tools.combined.follow(self.assembly)
                self.assembly_ui.rebuild()
                self._simulations_changed()
                self.status_message.setText("Redo")
            return
        if self.document.redo():
            self.rebuild()
            self._sync_sheet_tab()
            self.status_message.setText("Redo")

    # ============================================================== plumbing

    def _on_escape(self) -> None:
        if getattr(self, "_section_pick", False) or (
                getattr(self, "section_bar", None) is not None
                and self.section_bar.isVisible()):
            self._end_section(keep=False)
            return
        # cancel the innermost operation first; Esc never leaves a sketch
        if self.comments.stop():
            return
        study = next((s for s in self.simulations if s.active), None)
        if study is self.free and study is not None:
            study.leave()
            return
        if study is not None:
            if study.dialog is not None:
                study.dialog.close()
            return
        if self.in_drawing:
            # placing views stops, or the selection on the sheet goes
            self.drawing_ui.on_escape()
            return
        if self.in_cam:
            if self.cam_ui.on_escape():
                return
            self.viewport.clear_selection()
            return
        if self.in_assembly:
            if self.asm_sketch.editing:
                return   # the editor handles its own Esc
            if self.asm_sketch.dialog is not None:
                self.asm_sketch.close_dialog()
                return
            if self.asm_sketch.cancel_pick():
                return
            if self.assembly_ui.on_escape():
                return
            self.viewport.clear_selection()
            return
        if self._active_dialog is not None:
            self._active_dialog.cancel()
            return
        if self.model_annotate.active:
            self.model_annotate.cancel()
            return
        if self.work_pick.cancel():
            return
        if self._plane_tool_active:
            self._end_plane_tool()
            self.status_message.setText("Cancelled.")
            return
        if self._pending_plane_pick:
            self._pending_plane_pick = False
            self.viewport.hide_plane_picker()
            self.set_pick_mode(None)
            self._cancel_sketch_redefine()
            self.status_message.setText("Cancelled.")
            return
        if self.editor.active:
            return   # the editor handles its own Esc
        self.viewport.clear_selection()

    def _build_in_place_return(self) -> None:
        """The way back out, at the right-hand end of the ribbon.

        Past the stretch, on a panel of its own, because it is not a
        modelling command: it is the door. Both the part ribbon and the
        assembly ribbon carry one, since what you stepped into might be
        either.
        """
        self.in_place = []          # the levels descended, deepest last
        self._in_place_docs = {}    # path -> the document opened in place
        self.session.in_place = self._in_place_docs
        self._browse_docs = {}      # path -> a document we only read
        # a frame reads its skeleton as it is on screen, unsaved edits too
        from ..core import frames as core_frames
        core_frames.live_document = self._live_document
        # guards the one rebuild a rule is allowed to cause
        self._rules_running = False
        self._activating = False
        self._ghosts = []           # what to draw around whatever is open
        self._in_place_panels = []
        # on every tab, as Inventor has it: a sheet metal part's own tab is
        # in front from the start and had no way back.  A sketch, the flat
        # pattern and the environments have a Finish of their own
        for title in dict.fromkeys((TAB_SHEET,) + PART_TABS + ASSEMBLY_TABS):
            tab = self.ribbon.tab(title)
            if tab is None:
                continue
            # at the end of the feature panels rather than out at the far
            # right: the eye follows the ribbon left to right and stops
            # where the commands stop, and a button parked past a gap of
            # empty ribbon is a button nobody finds
            panel = tab.add_panel("Return")
            button = panel.add_big("return_up", "Return",
                                   "Go back up one level")
            button.clicked.connect(self.finish_in_place)
            self._in_place_panels.append(panel)
        self._sync_in_place()

    def _sync_in_place(self) -> None:
        for panel in self._in_place_panels:
            panel.setVisible(bool(self.in_place))

    # -- editing inside an assembly, without leaving it --------------------
    #
    # The thing that makes it in place is that no tab opens. The window
    # keeps the assembly it is on and repoints the tree, the ribbon and
    # the view at whatever was double-clicked, which may be a part or
    # another assembly. Descending is a stack, because an assembly can
    # hold an assembly that holds the part you were after, and Return
    # comes back up exactly one level of it.
    #
    # The part never moves. Its sketches, planes and features were all
    # built in its own frame, and a part that shifted when you opened it
    # would put every one of them somewhere else. So the rest of the
    # machine is what moves: ghosted, unpickable, and carried down each
    # level by the same transform, which is why this composes to any
    # depth.

    def edit_in_place(self, occurrence_id: int) -> None:
        """Step into a component and edit it where it sits."""
        parent = self.assembly
        occurrence = parent.occurrence(occurrence_id) if parent else None
        if occurrence is None:
            return
        path = parent.component_path(occurrence)
        if path is None:
            QtWidgets.QMessageBox.warning(
                self, "Edit in Place",
                "%s cannot be found at %s."
                % (occurrence.label, occurrence.ref.path or "(no path)"))
            return
        open_tab = self.session.by_path(path)
        if open_tab is not None and open_tab is not self.session.active:
            # Inventor's way: a part that already has a tab of its own is
            # edited there, in the one place, rather than a second time in
            # here with the two copies left to disagree
            self.activate(open_tab)
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "%s is open in its own tab, so it is edited there."
                % occurrence.label)
            return
        try:
            child = self._in_place_document(path)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(
                self, "Edit in Place",
                "%s could not be opened: %s" % (occurrence.label, exc))
            return

        seen = self.viewport.camera_state()
        where = occurrence.placement.location()
        self.in_place.append({
            "document": parent,
            "label": occurrence.label,
            "occurrence": occurrence_id,
            "ghosts": self._ghosts,
            "camera": seen,
            # how to carry the view back up: this level's placement
            "placement": where.Transformation(),
            # and the section, as it was framed up there
            "section_carry": getattr(self, "_section_carry", None),
        })
        # everything already ghosted, plus this level's siblings, all moved
        # into the frame of the thing we are stepping into
        back = where.Inverted()
        ghosts = [dict(g, shape=g["shape"].Moved(back)) for g in self._ghosts]
        ghosts.extend(self._sibling_ghosts(parent, occurrence_id))
        self._ghosts = ghosts

        self.viewport.clear_selection()
        self._show_in_place(child)
        self._carry_section(back.Transformation())
        # The part stays in its own frame and the machine moves into it, so
        # the view moves with the machine: the same parts in the same places
        # on screen, only now the one double-clicked is the one being edited.
        # On a part placed far from the origin, every part of an Inventor
        # export, the view used to jump somewhere else entirely.
        if seen is not None:
            self.viewport.restore_camera(
                Viewport.carried(seen, back.Transformation()))
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Editing %s.  Return goes back to %s."
            % (" > ".join(level["label"] for level in self.in_place[1:]
                          ) or occurrence.label,
               getattr(parent, "title", "the assembly")))

    def finish_in_place(self) -> None:
        """Back up one level, carrying whatever was changed with us."""
        if not self.in_place:
            return
        level = self.in_place.pop()
        self._ghosts = level["ghosts"]
        parent = level["document"]
        # the view as it is now, carried back up, so turning the part round
        # while inside is not undone on the way out
        here = self.viewport.camera_state()
        # back out of the part: the component stops being the live one and
        # the tree goes back to showing what holds things together
        self.assembly_ui.browser.set_active(None)
        self.assembly_ui.browser.set_mode("assembly")
        self.assembly_panel.sync()

        self._show_in_place(parent)
        # the section exactly as it was set up there
        self._section_carry = level.get("section_carry")
        if getattr(self, "_section", None) is not None:
            self._apply_section()
        if here is not None and level.get("placement") is not None:
            self.viewport.restore_camera(
                Viewport.carried(here, level["placement"]))
        elif level.get("camera") is not None:
            self.viewport.restore_camera(level["camera"])
        self._sync_in_place()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Back in %s.  %s is updated."
            % (getattr(parent, "title", "the assembly"), level["label"]))

    def _in_place_document(self, path: str):
        """The document behind a component, opened once and kept.

        Kept because it holds edits that have not been saved yet: drop it
        and the work goes with it. It is also what the shape provider
        hands the assembly, so what you see around you is what you just
        changed rather than what is still on disk.
        """
        key = os.path.normcase(os.path.abspath(path))
        held = self._in_place_docs.get(key)
        if held is not None and self.session.by_path(path) is None \
                and getattr(held, "held_stamp", None) != self._stamp(path) \
                and self._let_go_in_place(path):
            held = None         # the file was written since, somewhere else
        if held is not None:
            return held
        entry = self.session.by_path(path)
        if entry is not None:
            # already open in a tab: one document, not two, or they will
            # disagree and one of them will lose
            document = entry.document
        else:
            document = assembly_core.open_any(path)
            if hasattr(document, "library"):
                document.library.provider = self._shape_provider
                document.library.live = self._live_document
            if hasattr(document, "part_opener"):
                document.part_opener = self._in_place_document
        self._in_place_docs[key] = document
        document.held_stamp = self._stamp(path)
        document.rebuild()
        return document

    @staticmethod
    def _stamp(path: str):
        """When a file was last written, None where it is not there."""
        try:
            return os.path.getmtime(path)
        except OSError:
            return None

    def _let_go_in_place(self, path: str) -> bool:
        """Drop the copy kept from an edit in place, so that the file, or
        the tab, is the part again; not one with changes still to save, nor
        one being edited."""
        key = os.path.normcase(os.path.abspath(path))
        held = self._in_place_docs.get(key)
        if held is None or getattr(held, "modified", False) \
                or self.in_place and held is not None and (
                    held in (self.document, self.assembly)
                    or any(level["document"] is held
                           for level in self.in_place)):
            return False
        del self._in_place_docs[key]
        return True

    def _saved_under(self, document, written: str) -> None:
        """After a Save As the document is the new file. An assembly that
        held it as the old one has the old file there again."""
        now = os.path.normcase(os.path.abspath(written))
        for key, held in list(self._in_place_docs.items()):
            if held is not document or key == now:
                continue
            del self._in_place_docs[key]
            for entry in self.session:
                library = getattr(entry.document, "library", None)
                if library is None:
                    continue
                library.forget(key)
                for holder in entry.holders_of(key):
                    library.forget(holder)

    def _kept_in_place(self, path: str):
        """For a file about to have a tab: the copy an edit in place left
        with changes still to save, which the tab goes on with.  One part,
        one document: a second one beside it hid the tab's edits from the
        assembly, and was saved over them with it."""
        if self._let_go_in_place(path):
            return None
        key = os.path.normcase(os.path.abspath(path))
        held = self._in_place_docs.get(key)
        if held is not None and self._written_since(held, path) \
                and not any(level["document"] is held
                            for level in self.in_place) \
                and held not in (self.document, self.assembly):
            # changed on both sides: only the person can say which
            answer = QtWidgets.QMessageBox.question(
                self, APP_NAME,
                "%s was saved somewhere else after it was changed in the "
                "assembly, and those changes are not saved. Open the file "
                "as it is now and drop them?" % os.path.basename(path),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No)
            if answer == QtWidgets.QMessageBox.Yes:
                del self._in_place_docs[key]
                return None
            held.held_stamp = self._stamp(path)     # and not asked again
        return held

    def _written_since(self, held, path: str) -> bool:
        """Whether a file was written by something else since the copy kept
        of it was read or saved."""
        stamp = getattr(held, "held_stamp", None)
        return stamp is not None and self._stamp(path) not in (None, stamp)

    def component_document(self, path: str):
        """The document behind a component, for listing what it is made of.

        Cached, because the Modeling view asks for every component and an
        assembly of any size would otherwise re-read the same files on
        every refresh. A file that will not open gives nothing back rather
        than taking the tree down.
        """
        key = os.path.normcase(os.path.abspath(path))
        held = self._in_place_docs.get(key)
        if held is not None:
            return held
        stamp = self._stamp(path)
        seen, held = self._browse_docs.get(key) or (None, None)
        if held is not None and seen == stamp:
            return held
        try:
            document = assembly_core.open_any(path)
            document.rebuild()
        except Exception:
            return None
        self._browse_docs[key] = (stamp, document)
        return document

    def _live_document(self, path: str):
        """The document behind a file as it is being edited now, or None
        when it is only on disk."""
        held = self._in_place_docs.get(os.path.normcase(os.path.abspath(path)))
        if held is not None:
            return held
        entry = self.session.by_path(path)
        return entry.document if entry is not None else None

    def _shape_provider(self, path: str):
        """What an assembly should use for a file being edited right now."""
        held = self._in_place_docs.get(os.path.normcase(os.path.abspath(path)))
        shape = getattr(held, "shape", None) if held is not None else None
        if shape is not None and not shape.IsNull():
            return shape
        return self.session.live_shape(path)

    def _sibling_ghosts(self, doc, occurrence_id: int):
        """The rest of one assembly, ready to draw around one component."""
        out = []
        for oid, shape in assembly_core.in_frame_of(doc, occurrence_id):
            occurrence = doc.occurrence(oid)
            path = doc.component_path(occurrence) if occurrence else None
            look = (doc.library.appearance(path)
                    if path and os.path.exists(path) else None)
            # A ghost is the part's own appearance made see-through, not a
            # transparency laid over it afterwards: opacity goes in through
            # the same door the cab glass uses, which is the one that
            # survives the presentation being computed.
            ghost = copy.copy(look) if look is not None else Appearance()
            ghost.opacity = 0.14
            self._ghost_id -= 1
            out.append({
                "id": self._ghost_id,
                "shape": shape,
                "appearance": ghost,
                "pickable": False,
                # which component it is, and of which assembly: what
                # Project Geometry needs to tie a sketch to it
                "occurrence": oid,
                "owner": id(doc),
            })
        return out

    def _in_place_feature_item(self, feature_id: int):
        """The part tree's row for a feature of the part edited in place.

        The part tree is kept on that part while it is edited in place,
        though the assembly's tree is the one on screen, so its menus,
        which already know everything a feature can do, are used as they
        are rather than copied into the assembly's tree and left behind
        every time one is added."""
        from . import browser as browser_mod
        if not self.in_place or not self.in_part:
            return None
        if self.browser._doc is not self.document:
            self.browser.set_document(self.document)
        for item in self.browser._iter_items():
            if item.data(0, browser_mod.ROLE_KIND) == "feature"                     and item.data(0, browser_mod.ROLE_ID) == feature_id:
                return item
        return None

    def _in_place_feature_menu(self, feature_id: int):
        item = self._in_place_feature_item(feature_id)
        return self.browser.menu_for(item) if item is not None else None

    def _in_place_rename(self, feature_id: int) -> None:
        feature = self.document.feature(feature_id) if self.in_part else None
        if feature is not None:
            self.browser._rename(feature_id, feature.name)

    def _put_out_hovered(self) -> None:
        """What the row under the pointer lit up was drawn where it is in
        the document left, which is somewhere else in the next one."""
        self.assembly_ui.show_hover("", 0)
        self._tree_hovered("", "")

    def _show_in_place(self, document) -> None:
        """Point the whole window at one document, without opening a tab."""
        is_assembly = isinstance(document, AssemblyDocument)
        doc_type = fileformat.ASSEMBLY if is_assembly else fileformat.PART
        self._put_out_hovered()
        self.document = document if not is_assembly else Document()
        self.assembly = document if is_assembly else None
        self._set_workspace(doc_type)
        self._sync_in_place()
        self.viewport.orient_cube()

        if is_assembly:
            self.assembly_ui.browser.set_active(None)
            self.assembly_ui.browser.set_document(self.assembly)
            self.assembly_ui.ghosts = self._ghosts
        else:
            self.assembly_ui.ghosts = []
            # the part tree follows the part, hidden behind the assembly's,
            # so its menus act on the part being edited (GitHub #39)
            self.browser.set_document(document)
            self.rebuild(keep_camera=True)
            # The tree does not change when you step into a part: the
            # assembly stays, the part is bolted inside it, and its
            # features are the ones that open. Swapping the whole browser
            # for the part's own tree is what made everything else
            # disappear.
            if self.in_place:
                level = self.in_place[-1]
                self.assembly_ui.browser.set_document(level["document"])
                self.assembly_ui.browser.set_active(level["occurrence"])
                self.browser_stack.setCurrentWidget(self.assembly_panel)
                self.assembly_panel.sync()
                self.browser_dock.setWindowTitle("Assembly")
        # This also rebuilds the assembly from the live component provider.
        # Its browser and ghosts are ready, so a single redraw is enough.
        self._material_changed()
        self.rules_panel.set_document(document)
        if not is_assembly and self._ghosts:
            # last, after the part is drawn and the strip has caught up:
            # anything that redraws the body afterwards takes the ghosts'
            # transparency with it
            self.viewport.set_components(self._ghosts, keep_camera=True)

    def _rules_dock_shown(self, visible: bool) -> None:
        if visible:
            self.rules_panel.set_document(self.active_document)

    def show_chat(self):
        """Open the AI Chat panel."""
        from . import chat_ui
        return chat_ui.show(self)

    def toggle_chat(self) -> None:
        chat = getattr(self, "chat_dock", None)
        if chat is not None and chat.isVisible():
            chat.hide()
        else:
            self.show_chat()

    def describe_model(self, text: str) -> None:
        """A description written on the start page, to be built."""
        self.show_chat().start(text)

    def show_rules(self) -> None:
        """Open the icLogic panel on whatever document is in front."""
        self.rules_panel.set_document(self.active_document)
        self.rules_dock.show()
        self.rules_dock.raise_()
        # asked for: it stays open whatever is in front next
        self._rules_opened_itself = False

    def _rules_changed(self) -> None:
        """A rule moved something, so the model has to catch up."""
        if self.in_assembly:
            # Form sliders edit parameters before requesting this redraw.
            # Apply their watched placement rules before showing components;
            # what only moved is shifted, not drawn again
            self.run_rules()
            self.assembly_ui.follow()
        elif self.in_part:
            self.rebuild(keep_camera=True)

    def run_rules(self) -> None:
        """Run the rules that asked to run after a rebuild.

        Only on a trusted document, and only once: a rule that changes a
        parameter gets one rebuild out of it, not a conversation. Running
        again from inside that rebuild is how a rule that sets a parameter
        every time turns into a model that never settles.
        """
        document = self.active_document
        rules = getattr(document, "rules", None)
        if (rules is None or self._rules_running
                or not core_rules.document_trusted(document)):
            return
        self._rules_running = True
        results = []
        try:
            results = rules.run_event(document, "on_rebuild")
            if any(r.changed for r in results):
                document.rebuild()
            failed = [r for r in results if not r.ok]
            if failed:
                self.status_message.setStyleSheet("color: %s;" % C.error)
                self.status_message.setText(failed[0].summary())
        finally:
            self._rules_running = False
        if results:
            self.rules_panel.refresh()

    # ------------------------------------------------ rebuilds in a worker

    def _install_remote(self) -> None:
        """Let slow rebuilds happen in a worker while the window stays live."""
        if workers.ENABLED:
            core_document.REMOTE = self._remote_rebuild
            core_document.WAIT = self._wait_responsive

    def _prime(self, document) -> None:
        """Have a worker build its own copy of a part, ready for later.

        The first slow rebuild then only builds what changed, instead of the
        whole part from nothing in a worker that has never seen it.
        """
        helpers = workers.pool()
        if helpers is None or core_document.REMOTE is None \
                or not isinstance(document, Document):
            return
        try:
            helpers.submit_to(document.remote_key, "rebuild",
                              **document.remote_request(prime=True))
        except Exception:
            pass

    def build_ahead(self, document):
        """Spare cores to build a part's nearby values, or None.

        Only for a part, only with workers, and only with more than one:
        the part's own worker never builds ahead, it stays free for the
        value the slider actually stops on.
        """
        helpers = workers.pool()
        if helpers is None or core_document.REMOTE is None \
                or not isinstance(document, Document) or helpers.size < 2:
            return None
        return core_ahead.BuildAhead(document, helpers)

    def _remote_rebuild(self, document):
        """Rebuild in a worker, keeping the window alive until it is done.

        Returns None, to have it built here after all, when no worker is
        ready or the worker could not do it.
        """
        ahead = getattr(document, "ahead", None)
        if ahead is not None:
            # already being built on a spare core, because a slider was
            # heading here: waiting for that is quicker than starting over
            report = ahead.take(document, wait=self._wait_responsive)
            if report is not None:
                return report
        helpers = workers.pool()
        if helpers is None or helpers.ready == 0:
            return None
        request = document.remote_request()
        future = helpers.submit_to(document.remote_key, "rebuild", **request)
        looks = self._quick_looks(document, helpers, future)
        try:
            result = self._wait_responsive(future)
        except Exception:
            return None
        finally:
            looks.finish()
        return document.apply_remote(result, request)

    def _quick_looks(self, document, helpers, exact) -> "_QuickLooks":
        """Spare cores build a quick look at a slow rebuild while one core
        builds it exactly, and the quick look is drawn when it comes, until
        the exact one replaces it.  See Document.preview_requests."""
        looks = _QuickLooks(self, document, exact)
        if document is not self.document or self.in_place \
            or getattr(self, "_active_dialog", None) is not None \
            or getattr(self, "flat_mode", False) or self.editor.active:
            return looks
        try:
            spare = max(0, helpers.ready - 1)
            requests = document.preview_requests(spare)
        except Exception:
            return looks
        for request in requests:
            taken = [document.remote_key] + [r["key"] for r in looks.requests]
            if not helpers.bind(request["key"], avoid=taken):
                break
            looks.add(request, helpers.submit_to(request["key"], "rebuild",
                                                 **request))
        return looks

    def _wait_responsive(self, future, message: str = "Rebuilding..."):
        """Wait for a worker without the window going dead.

        The window keeps painting, the view keeps panning, orbiting and
        zooming, and an icLogic form keeps taking slider drags. What could
        change the model underneath the rebuild, a click in the tree, the
        ribbon, a key, waits until it is done: it is a moment, and the
        alternative is a rebuild answering a question nobody is asking
        any more.
        """
        if future.done():
            return future.result()
        loop = QtCore.QEventLoop(self)
        relay = _Relay()
        relay.done.connect(loop.quit, QtCore.Qt.QueuedConnection)
        future.add_done_callback(lambda _f: relay.done.emit())
        hold = _HoldInput(self.viewport)
        app = QtWidgets.QApplication.instance()
        app.installEventFilter(hold)
        self.viewport.busy = True
        # Qt runs a keyboard shortcut before any filter sees the key, so
        # Ctrl+Z would undo underneath the rebuild; shortcuts are switched
        # off for the wait instead, and back on after
        paused = []
        for shortcut in self.findChildren(QtGui.QShortcut):
            if shortcut.isEnabled():
                shortcut.setEnabled(False)
                paused.append(shortcut)
        for action in self.findChildren(QtGui.QAction):
            if action.isEnabled() and not action.shortcut().isEmpty():
                action.setEnabled(False)
                paused.append(action)
        said = self.status_message.text()
        busy = QtCore.QTimer(self)
        busy.setSingleShot(True)
        busy.setInterval(250)
        cursor = [False]

        def show_busy() -> None:
            self.status_message.setText(message)
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.BusyCursor)
            cursor[0] = True

        busy.timeout.connect(show_busy)
        busy.start()
        try:
            if not future.done():
                loop.exec()
            if not future.done():
                # the program is ending, which ends every loop: waiting on
                # without one would stand still for as long as it takes
                raise workers.WorkerLost("closed while waiting for a worker")
        finally:
            busy.stop()
            app.removeEventFilter(hold)
            for held in paused:
                held.setEnabled(True)
            self.viewport.busy = False
            if cursor[0]:
                QtWidgets.QApplication.restoreOverrideCursor()
                self.status_message.setText(said)
        return future.result()

    def _run_event_rules(self, document, event: str) -> None:
        """Run what an open or a save sets off, and catch the model up."""
        rules = getattr(document, "rules", None)
        if rules is None or not len(rules) or self._rules_running:
            return
        if not core_rules.document_trusted(document):
            return
        self._rules_running = True
        try:
            results = rules.run_event(document, event)
        finally:
            self._rules_running = False
        if not results:
            return
        failed = [r for r in results if not r.ok]
        if failed:
            self.status_message.setStyleSheet("color: %s;" % C.error)
            self.status_message.setText(failed[0].summary())
        if any(r.changed for r in results) and \
                document is self.active_document:
            self._rules_changed()
        self.rules_panel.refresh()

    def _code_on_open(self, document) -> None:
        """A document just arrived: run it, or say plainly why not.

        Trusted, its on-open rules run. Not trusted but carrying code, the
        icLogic panel opens on it so the reason its code features show as
        failed, and the button that fixes that, are both in front of you
        rather than somewhere you would have to know to look.
        """
        rules = getattr(document, "rules", None)
        code = [f for f in getattr(document, "features", ()) or ()
                if isinstance(f, CodeFeature)]
        if rules is None or not (len(rules) or code):
            return
        if core_rules.document_trusted(document):
            self._run_event_rules(document, "on_open")
            return
        self.show_rules()
        # opened by the program, not asked for: it goes again when a file
        # with no code in it is in front (see activate)
        self._rules_opened_itself = True

        def warn() -> None:
            # after whatever the opener says, or "Opened ..." would hide it
            self.status_message.setStyleSheet("color: %s;" % C.warn)
            self.status_message.setText(
                "This document carries code that has not been allowed to "
                "run. Allow it in the icLogic panel if you trust where it "
                "came from.")
        QtCore.QTimer.singleShot(0, warn)

    def after_trust(self, document, paths) -> None:
        """Code was just allowed: build what could not be built before."""
        trusted = {os.path.normcase(os.path.abspath(p)) for p in paths if p}
        for entry in self.session.documents:
            library = getattr(entry.document, "library", None)
            if library is not None:
                for path in paths:
                    library.forget(path)
            other = entry.document
            if other is document or not getattr(other, "path", ""):
                continue
            if os.path.normcase(os.path.abspath(other.path)) in trusted \
                    and hasattr(other, "features"):
                try:
                    other.rebuild()
                except Exception:
                    pass
        if document is self.active_document:
            self._rules_changed()
        self._run_event_rules(document, "on_open")

    def new_code_feature(self) -> None:
        """Add a feature whose solid a script builds, and open it."""
        if not self.in_part:
            QtWidgets.QMessageBox.information(
                self, "Code Feature",
                "A code feature builds a solid, so it belongs in a part. "
                "Open or make a part first.")
            return
        if self.editor.active:
            self.finish_sketch()
        self.close_dialogs()
        snapshot = self.document.snapshot()
        self.document.push_undo()
        feature = CodeFeature()
        existing = {f.name for f in self.document.features}
        index = 1
        while "Code%d" % index in existing:
            index += 1
        feature.name = "Code%d" % index
        feature.source = CODE_STARTER
        if self.document.shape is not None:
            feature.operation = "join"
        # code you are writing yourself is code you meant to run
        self.document.rules.trusted = True
        self.document.add_feature(feature, self._insert_index())
        self._open_dialog(feature, is_new=True, snapshot=snapshot)

    def _component_activated(self, occurrence_id: int) -> None:
        """Double-click on a component: step into it and edit it there."""
        if self.in_assembly:
            self.edit_in_place(occurrence_id)

    def _leave_in_place_quietly(self) -> None:
        """Drop the in-place view for a tab change, keeping the edits.

        The documents stay: they may hold work nobody has saved, and the
        provider still hands their shapes to anything that places them.
        """
        if not self.in_place:
            return
        # the section goes back to the frame of the top level, which is
        # the document whose tab it stays with
        self._section_carry = self.in_place[0].get("section_carry")
        self.in_place = []
        self._ghosts = []
        self.assembly_ui.ghosts = []
        self.viewport.clear_components()
        self._sync_in_place()

    def _viewport_delete(self) -> None:
        """Delete in the 3D view, acting on whatever workspace is open."""
        if self.in_assembly:
            self.assembly_ui.delete_selected()

    def _viewport_enter(self) -> None:
        """Enter: finish what is in hand, or with nothing in hand run the
        last ribbon command again, as Inventor does."""
        if self.model_annotate.accept_single() or self.comments.on_enter():
            return
        if self.editor.active or self.viewport.nav_mode is not None:
            return
        if QtWidgets.QApplication.activeModalWidget() is not None:
            return
        from . import ribbon
        ribbon.repeat_last()

    def _add_repeat(self, menu: QtWidgets.QMenu) -> None:
        """Repeat <command> on top of the 3D view's menu (FreeCAD #22932)."""
        from . import ribbon
        text = ribbon.last_command()
        if not text:
            return
        action = menu.addAction(icons.icon("redo", 16), "Repeat %s" % text)
        action.setShortcut(QtGui.QKeySequence("Return"))
        action.setShortcutVisibleInContextMenu(True)
        action.triggered.connect(ribbon.repeat_last)
        menu.addSeparator()

    def _viewport_menu(self, global_pos: QtCore.QPoint) -> None:
        menu = QtWidgets.QMenu(self)
        self._add_repeat(menu)
        if self.in_cam:
            self.cam_ui.context_menu(menu)
            menu.exec(global_pos)
            return
        if self.in_assembly:
            self.assembly_ui.context_menu(menu)
            menu.exec(global_pos)
            return
        if self.editor.active:
            self.build_sketch_menu(menu)
        else:
            plane_name = self.viewport.picked_plane()
            if plane_name is not None:
                self._add_plane_menu(menu, plane_name)
                menu.addSeparator()

            faces = self.viewport.selected_faces()
            if faces:
                # the face under the cursor was just picked, so lead with the
                # thing you most likely right-clicked it for
                flat = plane_from_face(faces[0]) is not None
                action = menu.addAction(icons.icon("sketch", 16),
                                        "New Sketch on this Face")
                action.setEnabled(flat)
                if not flat:
                    action.setText("New Sketch (face is not flat)")
                action.triggered.connect(self._sketch_on_selected_face)

                plane = menu.addAction(icons.icon("plane", 16),
                                       "Work Plane from this Face")
                plane.setEnabled(flat)
                plane.triggered.connect(self._plane_from_selected_face)

                normal = menu.addAction(icons.icon("normal_to", 16), "Normal To")
                normal.setEnabled(flat)
                normal.setToolTip("Look straight at this face")
                normal.triggered.connect(self.normal_to_selected_face)

                paint = menu.addAction(i18n.tr("Face Appearance..."))
                paint.triggered.connect(lambda: self.browse_materials(True, faces))
                clear = menu.addAction(i18n.tr("Clear Face Appearance"))
                clear.triggered.connect(lambda: self._colour_faces(faces, ""))

                export = menu.addAction(icons.icon("export_dxf", 16),
                                        "Export Face as DXF...")
                export.setEnabled(flat)
                export.triggered.connect(self.export_face_dxf)
                menu.addSeparator()

                # Inventor's named geometry: rules, and assembly
                # constraints through the component, hold the face by name
                face = faces[0]
                current = self.document.name_of(face)
                assign = menu.addAction(
                    "Rename '%s'..." % current if current
                    else "Assign Name...")
                assign.setToolTip("Name this face, for rules and for "
                                  "constraints in an assembly")
                assign.triggered.connect(
                    lambda _=False, f=face, c=current: self.assign_name(f, c))
                if current:
                    drop = menu.addAction("Delete Name '%s'" % current)
                    drop.triggered.connect(
                        lambda _=False, c=current: self.remove_name(c))
                menu.addSeparator()

            menu.addAction(icons.icon("sketch", 16), "Start Sketch"
                           ).triggered.connect(self.start_sketch)
            menu.addSeparator()
            menu.addAction(icons.icon("fit", 16), "Fit All").triggered.connect(
                self.viewport.fit_all)
            menu.addAction(icons.icon("iso", 16), "Home View").triggered.connect(
                lambda: self.go_home())
        menu.exec(global_pos)

    # -- Home, and which face is Front --------------------------------------
    #
    # Inventor's house beside the view cube goes to the document's home
    # view; a right click on it sets that, or puts it back.  A right click
    # on the cube makes the face being looked at Front, or Top, and the
    # cube's faces and every named view follow.  Both are saved in the
    # document.

    def _view_setup(self):
        """Front, Top and Home of what is on screen; None for a CAM sheet,
        which keeps the stock ones."""
        if self.in_cam:
            return None
        doc = (self.assembly if self.in_assembly and self.assembly is not None
               else self.document)
        return getattr(doc, "view", None)

    def _view_document(self):
        return (self.assembly if self.in_assembly and self.assembly is not None
                else self.document)

    def go_home(self, animate: bool = True) -> None:
        """The home view: as it was set, or the isometric, fitted."""
        from ..core.viewsetup import ViewSetup
        setup = self._view_setup() or ViewSetup()
        vp = self.viewport
        home = setup.home
        if home and not home.get("fit") and home.get("camera"):
            camera = home["camera"]
            if animate:
                vp.animate_to(lambda: vp.restore_camera(camera),
                              duration_ms=vp.FIT_GLIDE_MS)
            else:
                vp.restore_camera(camera)
            return
        if home and home.get("camera"):
            eye, centre, up = home["camera"][:3]
            look = [centre[i] - eye[i] for i in range(3)]
        else:
            look, up = setup.orientation("iso")
        vp.aim(look, up, fit=True, animate=animate)

    def set_home(self, fit: bool) -> None:
        """Set Current View as Home: Fixed Distance keeps the camera as it
        is; Fit to View keeps the way it looks and fits whatever is there."""
        setup = self._view_setup()
        state = self.viewport.camera_state()
        if setup is None or state is None:
            return
        eye, centre, up, scale, orthographic = state
        setup.home = {"fit": bool(fit),
                      "camera": [list(eye), list(centre), list(up),
                                 float(scale), bool(orthographic)]}
        self._view_document().modified = True
        self._update_title()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Home is this view%s." % (", fitted to the part when you go there"
                                      if fit else ", exactly as it is"))

    def reset_home(self) -> None:
        """Home back to the isometric, and the view taken there, so the
        reset is seen and not only saved (GitHub #47)."""
        setup = self._view_setup()
        if setup is None:
            return
        changed = bool(setup.home)
        if changed:
            setup.home = None
            self._view_document().modified = True
            self._update_title()
        self.go_home()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Home is the isometric again." if changed else
            "Home is already the isometric; this is it.")

    def set_front(self, which: str = "front") -> None:
        """Set Current View as Front (or Top): the view exactly as it is,
        at whatever angle, is Front, and the cube turns to match; the named
        views and a drawing's views follow it."""
        setup = self._view_setup()
        state = self.viewport.camera_state()
        if setup is None or state is None:
            return
        eye, centre, up = state[0], state[1], state[2]
        look = [centre[i] - eye[i] for i in range(3)]
        if which == "top":
            setup.set_top(look, up)
        else:
            setup.set_front(look, up)
        self._view_document().modified = True
        self.viewport.orient_cube()
        self._update_title()
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "This view is %s now: the cube, Front, Top and the rest follow."
            % ("Top" if which == "top" else "Front"))

    def reset_front(self) -> None:
        """Front and Top back to the stock ones, and the view turned to the
        Front they now are, so the reset is seen (GitHub #47)."""
        setup = self._view_setup()
        if setup is None:
            return
        changed = not setup.is_default()
        if changed:
            setup.reset_front()
            self._view_document().modified = True
            self._update_title()
        self.viewport.orient_cube()
        self.viewport.set_view("front")
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Front and Top are the standard ones again." if changed else
            "Front and Top are already the standard ones; this is Front.")

    def build_cube_menu(self, menu: QtWidgets.QMenu) -> QtWidgets.QMenu:
        """The view cube's menu, as Inventor has it under the little arrow
        beside the cube: Home, and which view is Home, Front and Top."""
        setup = self._view_setup()
        menu.addAction(icons.icon("iso", 16), "Go Home").triggered.connect(
            lambda: self.go_home())
        if setup is None:
            return menu
        home = menu.addMenu("Set Current View as Home")
        fit = home.addAction("Fit to View")
        fit.setToolTip("Home looks this way, fitted to the whole part")
        fit.triggered.connect(lambda: self.set_home(True))
        fixed = home.addAction("Fixed Distance")
        fixed.setToolTip("Home is the view exactly as it is now")
        fixed.triggered.connect(lambda: self.set_home(False))
        # always there to press: greyed out it looked no different in the
        # dark theme, and pressing it did nothing (GitHub #47)
        reset = menu.addAction("Reset Home")
        reset.triggered.connect(self.reset_home)
        menu.addSeparator()
        menu.addAction(icons.icon("set_front", 16),
                       "Set Current View as Front").triggered.connect(
            lambda: self.set_front("front"))
        menu.addAction(icons.icon("set_top", 16),
                       "Set Current View as Top").triggered.connect(
            lambda: self.set_front("top"))
        reset = menu.addAction("Reset Front")
        reset.triggered.connect(self.reset_front)
        return menu

    def build_orbit_menu(self, menu: QtWidgets.QMenu) -> QtWidgets.QMenu:
        """What the little arrow under Orbit offers, as in Inventor: turning
        every way, turning with Z kept upright, and by an exact angle.  The
        way picked is the one in Preferences, for every orbit there is."""
        from ..core import prefs as core_prefs
        ways = QtGui.QActionGroup(menu)
        for text, way in (("Orbit", core_prefs.ORBIT_FREE),
                          ("Constrained Orbit", core_prefs.ORBIT_TURNTABLE)):
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(core_prefs.prefs().orbit == way)
            ways.addAction(action)
            action.triggered.connect(
                lambda _=False, w=way: self.orbit_the_way(w))
        menu.addAction("Rotate at Angle").triggered.connect(
            lambda: self.rotate_at_angle())
        return menu

    def orbit_the_way(self, way: str) -> None:
        """Orbit with the left button, from now on this way."""
        from ..core import prefs as core_prefs
        mine = core_prefs.prefs()
        if mine.orbit != way:
            mine.orbit = way
            try:
                mine.save()
            except OSError:
                pass                    # it still holds until the window goes
        if self.viewport.nav_mode != "orbit":
            self.viewport.set_nav_mode("orbit")

    _rotate_window = None

    def rotate_at_angle(self) -> None:
        """The little window that turns the view by an exact angle."""
        from .rotate_view import RotateAtAngle
        self.viewport.set_nav_mode(None)
        if self._rotate_window is not None:
            self._rotate_window.raise_()
            return
        window = self._rotate_window = RotateAtAngle(self.viewport, self)
        window.finished.connect(
            lambda _=0: setattr(self, "_rotate_window", None))
        window.show()

    def _cube_menu(self, global_pos: QtCore.QPoint) -> None:
        self.build_cube_menu(QtWidgets.QMenu(self)).exec(global_pos)

    def _add_plane_menu(self, menu: QtWidgets.QMenu, name: str) -> None:
        """Menu entries for a plane clicked in the viewport."""
        sketch = menu.addAction(icons.icon("sketch", 16),
                                "New Sketch on %s" % name)
        sketch.triggered.connect(
            lambda: self.start_sketch_on_plane(name))

        visible = menu.addAction("Visible")
        visible.setCheckable(True)
        visible.setChecked(self.document.plane_visible(name))
        visible.triggered.connect(
            lambda: self.toggle_plane_visibility(name))

        feature = next((f for f in self.document.features
                        if isinstance(f, WorkPlaneFeature) and f.name == name),
                       None)
        if feature is not None:
            edit = menu.addAction(icons.icon("edit", 16), "Edit Plane")
            edit.triggered.connect(
                lambda: self.edit_feature(feature.id))
            delete = menu.addAction(icons.icon("delete", 16), "Delete Plane")
            delete.triggered.connect(
                lambda: self.delete_feature(feature.id))

    def _sketch_on_selected_face(self) -> None:
        self._pending_plane_pick = True
        self._on_viewport_selection()

    def normal_to_selected_face(self) -> None:
        """Swing the camera round to look straight at the picked face."""
        faces = self.viewport.selected_faces()
        if not faces:
            return
        plane = plane_from_face(faces[0])
        if plane is None:
            self.status_message.setStyleSheet("color: %s;" % C.warn)
            self.status_message.setText("That face is not flat.")
            return
        self.viewport.look_normal_to(plane, animate=True,
                                     up=self._level_up(faces[0], plane))
        self.status_message.setStyleSheet("")
        self.status_message.setText("Looking normal to the selected face.")

    def _level_up(self, face, plane):
        """Which way is up when looking square at a face: along one of its
        straight edges, or square to one, whichever turns the view least.
        So an edge lies level or upright on the screen, and Set Current
        View as Front made from there gives square drawings."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_CurveType
        state = self.viewport.camera_state()
        now = state[2] if state else plane.ydir
        n = plane.normal
        best, score = None, -2.0
        for edge in kernel.edges(face):
            try:
                curve = BRepAdaptor_Curve(edge)
                if curve.GetType() != GeomAbs_CurveType.GeomAbs_Line:
                    continue
                d = curve.Line().Direction()
            except Exception:
                continue
            along = (d.X(), d.Y(), d.Z())
            across = (n[1] * along[2] - n[2] * along[1],
                      n[2] * along[0] - n[0] * along[2],
                      n[0] * along[1] - n[1] * along[0])
            for v in (along, across):
                for sign in (1.0, -1.0):
                    c = tuple(sign * x for x in v)
                    dot = sum(c[i] * now[i] for i in range(3))
                    if dot > score:
                        best, score = c, dot
        return best

    def export_face_dxf(self) -> None:
        """Write one flat face out as a 2D DXF profile."""
        from ..core import dxf

        faces = self.viewport.selected_faces()
        if not faces:
            return
        suggested = os.path.join(
            os.path.dirname(self.document.path) if self.document.path
            else self.project_folder(),
            "%s-face.dxf" % self.document.title)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Face as DXF", suggested, dxf.DXF_FILTER)
        if not path:
            return
        try:
            written = dxf.face_to_dxf(faces[0], path)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Export failed", str(exc))
            return
        self.status_message.setStyleSheet("")
        self.status_message.setText("Exported %s" % os.path.basename(written))

    def insert_sketch_image(self) -> None:
        """Insert Image: a picture from a file onto the sketch being
        edited, to trace over."""
        if not self.editor.active:
            return
        path, _filter = QtWidgets.QFileDialog.getOpenFileName(
            self, "Insert Image", "",
            "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;All files (*)")
        if path:
            self.editor.insert_image(path)

    def import_sketch_dxf(self, path: str = "") -> int:
        """A DXF's lines and text into the sketch being edited."""
        from ..core import dxfread
        if not self.editor.active:
            return 0
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Import DXF", self.project_folder(),
                "Drawings (*.dxf *.svg);;DXF (*.dxf);;SVG (*.svg);;"
                "All files (*)")
        if not path:
            return 0
        if path.lower().endswith(".svg"):
            return self._import_sketch_svg(path)
        try:
            found = dxfread.read(path)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, "Import DXF", str(exc))
            return 0
        sketch = self.editor.sketch
        self.editor.begin_change()
        # the geometry as it is drawn: true arcs and circles, polyline
        # bulges, the file's units, ends joined so outlines close into
        # regions to extrude (dxfprofile); the text as the title block
        # reader has always taken it
        from ..core import dxfprofile
        try:
            drawing = dxfprofile.read(path)
        except OSError:
            drawing = None
        if drawing is not None and drawing.count:
            dxfprofile.into_sketch(sketch, drawing)
            shapes = drawing.count
        else:
            shapes = 0
            for x1, y1, x2, y2 in found["lines"]:
                if math.hypot(x2 - x1, y2 - y1) > 1e-9:
                    sketch.add_line((x1, y1), (x2, y2))
                    shapes += 1
        scale = drawing.scale if drawing is not None else 1.0
        for x, y, height, words in found["texts"]:
            # a DXF text's height is its capitals'; a sketch text's size
            # is its font's, of which the capitals are about seven tenths
            sketch.add_text(x * scale, y * scale, words,
                            size=height * scale / 0.7)
        self.editor._touch()
        self.status_message.setText(
            "Imported %d shape(s) and %d text(s)%s."
            % (shapes, len(found["texts"]),
               "" if scale == 1.0 else ", %g mm a drawing unit" % scale))
        return shapes + len(found["texts"])

    def _import_sketch_svg(self, path: str) -> int:
        """An SVG's outlines into the sketch: lines, true arcs and circles,
        curves as splines, in millimetres from the file's own units."""
        from ..core import dxfprofile, svgprofile
        try:
            drawing = svgprofile.read(path)
        except (OSError, ValueError, SyntaxError) as exc:
            QtWidgets.QMessageBox.warning(self, "Import SVG", str(exc))
            return 0
        if not drawing.count:
            self.status_message.setText(
                "Nothing to import: the SVG has no outlines (text has to "
                "be converted to paths first).")
            return 0
        self.editor.begin_change()
        dxfprofile.into_sketch(self.editor.sketch, drawing)
        self.editor._touch()
        self.status_message.setText("Imported %d shape(s) from the SVG."
                                    % drawing.count)
        return drawing.count

    def export_sketch_dxf(self) -> None:
        from ..core import dxf

        if not self.editor.active:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Sketch as DXF",
            self.in_project("%s.dxf" % self.editor.sketch.name),
            dxf.DXF_FILTER)
        if not path:
            return
        try:
            written = dxf.sketch_to_dxf(self.editor.sketch, path)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Export failed", str(exc))
            return
        self.status_message.setText("Exported %s" % os.path.basename(written))

    def project_geometry(self) -> None:
        """Arm Project Geometry, then take the edges that get clicked.

        It used to flatten the entire body onto the sketch in one go, which
        is almost never what is wanted: you are after the one edge you are
        lining up against, and everything else is clutter that then has to
        be deleted.  So it is a tool now, and it takes what you point at.
        """
        if not self.editor.active:
            return
        # with no body yet there is still the origin to project
        self.editor.set_tool("project")
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Project Geometry: click a model edge, or a face to bring its "
            "whole outline onto this sketch, or an origin or work plane, "
            "axis or point in the tree. Esc when you are done.")

    def _tree_picked(self, kind: str, key: str) -> None:
        self._tree_pick = (kind, key)
        self._show_tree_pick()

    def _tree_hovered(self, kind: str, key: str) -> None:
        self._tree_hover = (kind, key)
        self._show_tree_pick()

    def _show_tree_pick(self) -> None:
        """Show a hidden plane, axis or sketch while it is picked in the tree.

        Highlighted, for as long as it stays picked: picking another puts
        the first back out of sight.  Its saved visibility is not touched;
        this is only so you can see what you are pointing at.
        """
        vp = self.viewport
        vp.remove_drawn(getattr(self, "_tree_pick_drawn", []))
        self._tree_pick_drawn = []
        doc = self.document
        projecting = (self.editor.active
                      and getattr(self.editor, "tool", None) == "project")
        if (doc is None or self.in_assembly
                or (self.editor.active and not projecting)
                or not hasattr(doc, "planes")):
            vp.redraw()
            return
        # what is picked, and what the pointer is over in the tree, so
        # running the pointer down a column of planes shows each in turn
        wanted = []
        for pair in (getattr(self, "_tree_pick", ("", "")),
                     getattr(self, "_tree_hover", ("", ""))):
            if pair[0] and pair not in wanted:
                wanted.append(pair)
        drawn = []
        for kind, key in wanted:
            drawn += self._draw_tree_item(kind, key)
        self._tree_pick_drawn = drawn
        vp.redraw()

    def _draw_tree_item(self, kind: str, key: str) -> list:
        """Draw one hidden tree item highlighted; what was drawn."""
        vp = self.viewport
        doc = self.document
        from OCP.Graphic3d import Graphic3d_ZLayerId_Default
        from ..core.features import SketchFeature, WorkPlaneFeature
        size = self._picker_size()
        colour = C.highlight
        with vp.collecting() as drawn:
            if kind == "plane" and key in doc.planes \
                    and not doc.plane_visible(key):
                vp.draw_plane(doc.planes[key], size, colour,
                              layer=Graphic3d_ZLayerId_Default,
                              transparency=0.8)
            elif kind == "axis" and key in doc.axes and not vp.show_origin:
                axis = doc.axes[key]
                d, o = axis.direction, axis.origin
                vp.draw_edge(tuple(o[i] - d[i] * size for i in range(3)),
                             tuple(o[i] + d[i] * size for i in range(3)),
                             colour, 2.2)
            elif kind == "feature":
                try:
                    feature = doc.feature(int(key))
                except (TypeError, ValueError):
                    feature = None
                if (isinstance(feature, SketchFeature)
                        and feature.sketch is not None
                        and self.browser.is_sketch_hidden(feature.id, doc)):
                    self.editor.draw_reference(
                        feature.sketch, getattr(doc, "units", "mm") or "mm",
                        colour=colour)
                elif (isinstance(feature, WorkPlaneFeature)
                      and feature.name in doc.planes
                      and not doc.plane_visible(feature.name)):
                    vp.draw_plane(doc.planes[feature.name], size, colour,
                                  layer=Graphic3d_ZLayerId_Default,
                                  transparency=0.8)
                elif feature is not None and hasattr(doc, "feature_faces"):
                    # the faces it made, lit up on the model (GitHub #31)
                    try:
                        faces = doc.feature_faces(feature.id)
                    except Exception:
                        faces = []
                    if faces:
                        ais = vp.draw_tint(kernel.compound(faces) if len(
                            faces) > 1 else faces[0], colour, preview=False)
                        try:
                            # filled, not outlined: an overlay is drawn as
                            # infinite, which OCCT shows as an outline only
                            ais.SetDisplayMode(1)
                            ais.SetInfiniteState(False)
                            vp.context.SetTransparency(ais, 0.35, False)
                            vp.context.Redisplay(ais, False)
                        except Exception:
                            pass
        return drawn

    def _view_hovered(self, shape, occurrence: int) -> None:
        """The pointer over the model: the row of what it is over lit up in
        the tree, as Inventor does (GitHub #31)."""
        if self.in_assembly:
            controller = getattr(self, "assembly_ui", None)
            if controller is not None and hasattr(controller,
                                                  "view_hovered"):
                controller.view_hovered(shape, occurrence)
            return
        doc = self.document
        fid = None
        if (shape is not None and doc is not None and not self.editor.active
                and hasattr(doc, "feature_owning")):
            from OCP.TopAbs import TopAbs_FACE
            if shape.ShapeType() == TopAbs_FACE:
                try:
                    fid = doc.feature_owning(shape)
                except Exception:
                    fid = None
        self.browser.light_row("feature" if fid is not None else "", fid)

    def set_body_visibility(self, action: str, name: str) -> None:
        """Hide or show solid bodies, from the tree's right click."""
        doc = self.document
        if doc is None:
            return
        if action == "hide":
            doc.set_body_visible(name, False)
        elif action == "show":
            doc.set_body_visible(name, True)
        elif action == "others":
            doc.hide_other_bodies(name)
        elif action == "all":
            doc.show_all_bodies()
        elif action.startswith("print:"):
            # an area for the slicer, or the part's plastic again
            kind = action[len("print:"):]
            doc.push_undo()
            doc.set_print_area(name, {"as": kind, "infill": 40}
                               if kind == "infill" else {"as": kind})
        self.viewport.set_shape(doc.shown_shape(), keep_camera=True,
                                appearance=doc.material_appearance)
        if doc.print_areas or action.startswith("print:"):
            self._draw_visible_sketches()
        self._refresh_trees()
        self._update_title()

    def _tree_item_clicked(self, kind: str, key: str) -> None:
        """A click in the tree: projects it, if Project Geometry is on, or
        goes to the open feature dialog's pick field."""
        if self.work_pick.on_tree(kind, key):
            return
        if self.measure_dialog is not None \
                and self.measure_dialog.on_tree_pick(kind, key):
            return
        dialog = self._active_dialog
        if dialog is not None and hasattr(dialog, "on_tree_pick"):
            if dialog.on_tree_pick(kind, key):
                return
        if getattr(self, "_pending_plane_pick", False)                 and not self.editor.active:
            # New Sketch is waiting for a plane: one clicked in the tree is
            # it, hidden or not (GitHub #41)
            name = key if kind == "plane" else None
            if kind == "feature":
                from ..core.features import WorkPlaneFeature
                try:
                    feature = self.document.feature(int(key))
                except (TypeError, ValueError):
                    feature = None
                if isinstance(feature, WorkPlaneFeature):
                    name = feature.name
            if name and (name in self.document.planes
                         or name in STANDARD_PLANES):
                self._pending_plane_pick = False
                self.viewport.hide_plane_picker()
                self.set_pick_mode(None)
                self.start_sketch_on_plane(name)
                return
        if not self.editor.active or self.editor.tool != "project":
            return
        from ..core.features import WorkAxisFeature, WorkPlaneFeature
        doc = self.document
        what, geometry = None, None
        if kind == "plane":
            what, geometry = "plane", doc.planes.get(key)
        elif kind == "axis":
            what, geometry = "axis", doc.axes.get(key)
        elif kind == "origin_point":
            what, geometry = "point", (0.0, 0.0, 0.0)
        elif kind == "ucs_point":
            what, geometry = "point", (getattr(doc, "work_points", {}) or
                                       {}).get(key)
        elif kind == "feature":
            try:
                feature = doc.feature(int(key))
            except (TypeError, ValueError):
                feature = None
            if isinstance(feature, WorkPlaneFeature):
                what, geometry = "plane", doc.planes.get(feature.name)
            elif isinstance(feature, WorkAxisFeature):
                what, geometry = "axis", doc.axes.get(feature.name)
        if what is None:
            return
        made = self.editor.project_datum(what, geometry, self._picker_size())
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Projected it. Keep clicking, or Esc to finish." if made else
            "That is already on the sketch, or lies square to it.")

    @staticmethod
    def _is_face(shape) -> bool:
        from OCP.TopAbs import TopAbs_FACE
        try:
            return shape.ShapeType() == TopAbs_FACE
        except Exception:
            return False

    def _project_picked_edge(self) -> None:
        """One model edge was clicked while Project Geometry is running."""
        if not self.editor.active or self.editor.tool != "project":
            return
        picked = self.viewport.selected_shapes()
        source = None
        if picked and all(self._is_face(s) for s in picked):
            # Only a face of this part under the click: a line of another
            # sketch, or the edge of a part beside it, right there is what
            # was meant.  A part inside a box is seen through the box's
            # floor, and the floor took every click (GitHub #44).
            pos = getattr(self.viewport, "_press_pos", None)
            if pos is not None and (
                    self._reference_edge_at(pos.x(), pos.y()) is not None
                    or (self.in_place and self._neighbour_edge_at(
                        pos.x(), pos.y()) is not None)):
                picked = []
        if not picked:
            # not a model edge: a line of another sketch on show, which
            # Inventor projects the same way, kept tied to that line
            pos = getattr(self.viewport, "_press_pos", None)
            found = (self._reference_edge_at(pos.x(), pos.y(), True)
                     if pos is not None else None)
            if found is None:
                # editing in place: an edge of a part beside this one,
                # projected adaptively, so it follows that part; with Ctrl
                # held, a plain copy that follows nothing
                held = QtWidgets.QApplication.keyboardModifiers()
                plain = bool(held & QtCore.Qt.ControlModifier)
                if pos is not None and self._project_neighbour_edge(
                        pos.x(), pos.y(), adaptive=not plain):
                    return
                return
            edge, source = found
            picked = [edge]
        made = 0
        for shape in picked:
            made += self.editor.project_one(
                shape, body=self.document.shape, source=source)
        self.viewport.clear_selection()
        self.status_message.setStyleSheet("")
        if made:
            self.status_message.setText(
                "Projected %d edge(s). Keep clicking, or Esc to finish."
                % made)
        else:
            self.status_message.setText(
                "That is square to the sketch, so it projects to nothing. "
                "Pick another.")

    REFERENCE_PICK_PIXELS = 10

    def _neighbour_edge_at(self, x: int, y: int):
        """The edge of another component, ghosted round the part being
        edited in place, under a click: (edge as drawn here, the ghost's
        occurrence id), or None."""
        if not self.in_place:
            return None
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_Line

        owner = id(self.in_place[-1]["document"])
        best, best_d, which = None, self.REFERENCE_PICK_PIXELS, None
        for ghost in self._ghosts:
            if ghost.get("owner") != owner or "occurrence" not in ghost:
                continue
            for edge in kernel.edges(ghost["shape"]):
                try:
                    curve = BRepAdaptor_Curve(edge)
                except Exception:
                    continue
                u0, u1 = curve.FirstParameter(), curve.LastParameter()
                steps = 1 if curve.GetType() == GeomAbs_Line else 32
                screen = []
                for i in range(steps + 1):
                    p = curve.Value(u0 + (u1 - u0) * i / steps)
                    screen.append(self.viewport.project(
                        (p.X(), p.Y(), p.Z())))
                for (ax, ay), (bx, by) in zip(screen, screen[1:]):
                    dx, dy = bx - ax, by - ay
                    span = dx * dx + dy * dy
                    t = 0.0 if span == 0 else max(0.0, min(1.0, (
                        (x - ax) * dx + (y - ay) * dy) / span))
                    d = math.hypot(x - (ax + t * dx), y - (ay + t * dy))
                    if d < best_d:
                        best, best_d, which = edge, d, ghost["occurrence"]
        return None if best is None else (best, which)

    def neighbour_face_at(self, x: int, y: int):
        """Editing in place: the face of a part beside this one under the
        pointer, when nothing of this part is nearer (GitHub #49).
        (face as drawn here, the occurrence id), or None."""
        if not self.in_place:
            return None
        ray = self.viewport.ray_at(x, y)
        if ray is None:
            return None
        origin, way = ray
        own = self.document.shape if self.in_part else None
        nearest = math.inf
        if own is not None and not own.IsNull():
            hits = kernel.ray_hits(own, origin, way)
            nearest = hits[0] if hits else math.inf
        owner = id(self.in_place[-1]["document"])
        best = None
        for ghost in self._ghosts:
            if ghost.get("owner") != owner or "occurrence" not in ghost:
                continue
            for face in kernel.faces(ghost["shape"]):
                hits = kernel.ray_hits(face, origin, way)
                if hits and hits[0] < nearest - 1e-6:
                    nearest, best = hits[0], (face, ghost["occurrence"])
        return best

    def take_outside_face(self, feature, face, occurrence_id: int) -> str:
        """A face of a part beside this one given to a feature dialog's
        To: kept on the feature, and remembered for the link the assembly
        makes when the feature is committed.  The part's label, or ""."""
        level = self.in_place[-1] if self.in_place else None
        parent = level["document"] if level else None
        source = parent.occurrence(occurrence_id) if parent else None
        target = parent.occurrence(level["occurrence"]) if parent else None
        if source is None or target is None or source.shape is None:
            return ""
        from ..core.adaptive import to_part_frame

        refs = RefSet()
        try:
            refs.capture_from(source.shape, "face", [to_part_frame(
                face, source.placement, target.placement)])
        except Exception:                                   # noqa: BLE001
            refs = RefSet()
        feature.set_outside_face(face, source.label)
        # with the face it was for, so a Cancel that put the old one back
        # does not leave a link to be made by some later OK
        feature._outside_link = ((parent, target.id, source.id,
                                  refs.refs[0].to_dict(), feature.to_outside)
                                 if refs.refs else None)
        return source.label

    def parts_beside(self) -> List[Tuple[int, str]]:
        """Editing in place: the parts round this one Derive can bring in,
        as (occurrence id, label)."""
        level = self.in_place[-1] if self.in_place else None
        parent = level["document"] if level else None
        target = parent.occurrence(level["occurrence"]) if parent else None
        if target is None:
            return []
        own = os.path.normcase(parent.component_path(target) or "")
        out = []
        for o in parent.active():
            path = parent.component_path(o)
            if o.id != target.id and o.shape is not None and path \
                    and path.lower().endswith(".icpart") \
                    and os.path.normcase(path) != own:
                out.append((o.id, o.label))
        return out

    def derive_from(self, feature, occurrence_id: int) -> str:
        """The part beside this one, as it stands there, given to a Derive:
        what is wrong when it cannot be, or ""."""
        from ..core import derive
        level = self.in_place[-1] if self.in_place else None
        parent = level["document"] if level else None
        source = parent.occurrence(occurrence_id) if parent else None
        target = parent.occurrence(level["occurrence"]) if parent else None
        if source is None or target is None:
            return "Only another part can be derived, not an assembly."
        path = parent.component_path(source)
        why = derive.refusal(parent, source, target,
                             self._live_document(path) if path else None)
        if why:
            return why
        feature.held = False
        base = os.path.dirname(self.document.path or "")
        was = feature.only
        try:
            if not feature.source or os.path.normcase(os.path.abspath(
                    feature.source_path(base))) != os.path.normcase(
                    os.path.abspath(path)):
                feature.only = derive.starting(derive.source_solids(
                    path, source.state_key or "", live=True))
            derive.from_occurrence(feature, self.document, source, target,
                                   path)
        except Exception as exc:                            # noqa: BLE001
            feature.only = was
            return str(exc)
        feature._derive_link = (parent, target.id, source.id)
        return ""

    def derived_from_beside(self, feature):
        """The part of the assembly a Derive follows, or None."""
        level = self.in_place[-1] if self.in_place else None
        parent = level["document"] if level else None
        return next((link.source for link in (
            parent.adaptive if parent else ())
            if link.kind == "derive" and link.feature == feature.id
            and link.target == level["occurrence"]), None)

    def derive_part(self, path: str = "") -> None:
        """Another part's body brought in: from its file, held here by
        constraints, or, edited in an assembly, one of the parts round this
        one, where it stands there."""
        if not self.in_part:
            return
        if not path and self.parts_beside():
            self.new_feature(DeriveFeature)
            return
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Derive", self.project_folder(),
                "InventCraft part (*.icpart)")
        if not path:
            return
        self.new_feature(DeriveFeature, placed=True)
        dialog = self._active_dialog
        if dialog is not None and not dialog._take_file(path):
            dialog.cancel()

    def _link_derived(self, feature) -> None:
        """After Derive's OK: tied to the part beside this one through the
        assembly, or let go when it now comes from a file."""
        if not hasattr(feature, "_derive_link"):
            return
        pending = feature._derive_link
        del feature._derive_link
        level = self.in_place[-1] if self.in_place else None
        parent = level["document"] if level else None
        if parent is None:
            return
        if pending is not None and pending[0] is parent:
            parent.add_adaptive(pending[1], feature.id, 0, pending[2], {},
                                kind="derive")
            return
        kept = [link for link in parent.adaptive
                if not (link.kind == "derive" and link.feature == feature.id
                        and link.target == level["occurrence"])]
        if len(kept) != len(parent.adaptive):
            parent.adaptive = kept
            parent.modified = True

    def derive_action(self, action: str, feature_id: int) -> None:
        """A derived part's link: its part opened, the link suppressed or
        back on, or broken for good."""
        feature = self.document.feature(feature_id) if self.in_part else None
        if getattr(feature, "type_name", "") != "derive":
            return
        if action == "open":
            base = os.path.dirname(self.document.path or "")
            path = feature.source_path(base)
            if not os.path.isfile(path):
                QtWidgets.QMessageBox.warning(
                    self, "Derive", "%s is not there." % path)
                return
            self.open_path(path)
            return
        if action == "break" and QtWidgets.QMessageBox.question(
                self, "Break Link",
                "%s will stay as it is and no longer follow %s."
                % (feature.name, feature.source_name)) \
                != QtWidgets.QMessageBox.Yes:
            return
        self.document.push_undo()
        if action == "break":
            feature.let_go()
        else:
            feature.held = not feature.held
        self.document.modified = True
        self.rebuild()

    def collect_next_obstacles(self, feature) -> None:
        """To Next stopping at the parts round the one edited in place:
        copies of those in its way kept on the feature, and the link the
        assembly keeps them up to date by made on OK."""
        level = self.in_place[-1] if self.in_place else None
        parent = level["document"] if level else None
        target = parent.occurrence(level["occurrence"]) if parent else None
        if target is None:
            return
        from ..core.adaptive import next_obstacles
        try:
            shape = next_obstacles(parent, target, self.document, feature)
        except Exception:                                   # noqa: BLE001
            shape = None
        feature.set_next_obstacles(shape)
        feature._next_link = (parent, target.id)

    def _link_outside(self, feature_id: Optional[int]) -> None:
        """After OK: an extrusion run to another part's face is tied to
        that face through the assembly, so it follows it; one no longer
        run to another part's face lets its link go."""
        feature = (self.document.feature(feature_id)
                   if feature_id is not None and self.in_part else None)
        if getattr(feature, "type_name", "") == "derive":
            self._link_derived(feature)
            return
        if feature is None or not hasattr(feature, "to_outside"):
            return
        pending = getattr(feature, "_outside_link", None)
        feature._outside_link = None
        level = self.in_place[-1] if self.in_place else None
        parent = level["document"] if level else None
        if parent is None:
            return
        waiting = getattr(feature, "_next_link", None)
        feature._next_link = None
        has_next = any(link.kind == "next" and link.feature == feature.id
                       and link.target == level["occurrence"]
                       for link in parent.adaptive)
        if feature.next_others and feature.extent == "to_next":
            if not has_next and (waiting is None or waiting[0] is parent):
                parent.add_adaptive(level["occurrence"], feature.id, 0, 0,
                                    {}, kind="next")
        elif has_next:
            parent.adaptive = [
                link for link in parent.adaptive
                if not (link.kind == "next" and link.feature == feature.id
                        and link.target == level["occurrence"])]
            parent.modified = True
        if feature.to_outside and pending is not None \
                and pending[0] is parent and pending[4] == feature.to_outside:
            _parent, target, source, ref, _text = pending
            parent.add_adaptive(target, feature.id, 0, source, ref,
                                kind="extent")
        elif not feature.to_outside:
            before = len(parent.adaptive)
            parent.adaptive = [
                link for link in parent.adaptive
                if not (link.kind == "extent" and link.feature == feature.id
                        and link.target == level["occurrence"])]
            if len(parent.adaptive) != before:
                parent.modified = True

    def _clear_hovered_edge(self) -> None:
        if getattr(self, "_hovered_edge", None) is not None:
            self._hovered_edge = None
            self.viewport.show_hover(None)

    def _hover_neighbour_edge(self, x: int, y: int) -> None:
        """While Project Geometry runs, light up the line a click here would
        take that the model's own highlight does not: a line of another
        sketch on show (GitHub #38), or in a part edited in place the edge
        of a part beside it.  A model edge or corner under the pointer is
        lit up by the view itself and wins."""
        edge = None
        if (self.editor.active
                and getattr(self.editor, "tool", None) == "project"):
            ctx = self.viewport.context
            on_model = False
            try:
                # an edge or a corner of this part under the pointer is
                # lit by the view and wins; a face does not, or a part seen
                # through it could never be reached (GitHub #44)
                on_model = (ctx.HasDetected() and ctx.HasDetectedShape()
                            and not self._is_face(ctx.DetectedShape()))
            except Exception:
                pass
            if not on_model:
                edge = self._reference_edge_at(x, y)
                if edge is None and self.in_place:
                    found = self._neighbour_edge_at(x, y)
                    edge = found[0] if found is not None else None
        if edge is self._hovered_edge or (
                edge is not None and self._hovered_edge is not None
                and edge.IsSame(self._hovered_edge)):
            return
        self._hovered_edge = edge
        self.viewport.show_hover(edge, C.accent)

    def _project_neighbour_edge(self, x: int, y: int,
                                adaptive: bool = True) -> bool:
        """Project another component's edge onto the sketch being drawn in
        a part edited in place, tied to that component through the
        assembly so it follows it (Inventor's adaptive projection).  Not
        adaptive, as with Ctrl held, it is a plain copy where the edge is
        now: grounded, following nothing, and the part stays as it was."""
        found = self._neighbour_edge_at(x, y)
        if found is None or self._sketch_feature_id is None:
            return False
        edge, source_id = found
        level = self.in_place[-1]
        parent = level["document"]
        target = parent.occurrence(level["occurrence"])
        source = parent.occurrence(source_id)
        if target is None or source is None or source.shape is None:
            return False
        if not adaptive:
            made = self.editor.project_one(edge)
            self.status_message.setStyleSheet("")
            self.status_message.setText(
                "Projected from %s, not adaptive: it stays where it is if "
                "%s moves. Keep clicking, or Esc to finish." % (
                    source.label, source.label) if made else
                "That edge is square to the sketch, so it projects to "
                "nothing. Pick another.")
            return True
        from ..core.adaptive import to_part_frame
        from ..core.naming import RefSet

        refs = RefSet()
        try:
            refs.capture_from(source.shape, "edge", [to_part_frame(
                edge, source.placement, target.placement)])
        except Exception:
            refs = RefSet()
        if not refs.refs:
            return False
        self.editor.last_projection = None
        made = self.editor.project_one(edge, source={"adaptive": 0})
        record = getattr(self.editor, "last_projection", None)
        if not made or record is None:
            self.status_message.setText(
                "That edge is square to the sketch, so it projects to "
                "nothing. Pick another.")
            return True
        link = parent.add_adaptive(target.id, self._sketch_feature_id,
                                   record.id, source.id,
                                   refs.refs[0].to_dict())
        record.source = {"adaptive": link.id}
        self.status_message.setStyleSheet("")
        self.status_message.setText(
            "Projected from %s, adaptive: it follows %s when that moves or "
            "changes. Keep clicking, or Esc to finish."
            % (source.label, source.label))
        return True

    def _sketches_extent(self):
        """How big the part's sketches are, and where their middle is: what
        a sketch started in a part with no solid yet is framed on, rather
        than a patch round the origin the size of a coin.  (180, None)
        when there is nothing drawn."""
        lo, hi = [math.inf] * 3, [-math.inf] * 3
        for sketch in self.document.all_sketches().values():
            for p in sketch.points.values():
                q = sketch.plane.to_3d(p.x, p.y)
                lo = [min(a, b) for a, b in zip(lo, q)]
                hi = [max(a, b) for a, b in zip(hi, q)]
        if lo[0] == math.inf:
            return 180.0, None
        size = max(b - a for a, b in zip(lo, hi))
        return max(180.0, size * 1.25), tuple((a + b) / 2
                                              for a, b in zip(lo, hi))

    def _feature_id_of_sketch(self, sketch) -> int:
        """The feature a sketch object belongs to, or 0."""
        return next((f.id for f in self.document.sketch_features()
                     if f.sketch is sketch), 0)

    def _reference_edges(self, sketch) -> list:
        """(entity id, edge, points along it) for every line and curve of a
        sketch on show, kept while the sketch is unchanged: the pointer
        asks for them on every move while Project Geometry runs, and
        making the edges again each time is what that cannot afford."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        cache = self.__dict__.setdefault("_reference_edge_cache", {})
        key = (id(sketch), len(sketch.entities), len(sketch.points),
               tuple((p.x, p.y) for p in list(sketch.points.values())[:64]))
        held = cache.get(id(sketch))
        if held is not None and held[0] == key:
            return held[1]
        out = []
        for eid, entity in sketch.entities.items():
            if entity.kind == "point":
                continue
            try:
                edge = kernel._sketch_edge(sketch, eid)
            except Exception:
                edge = None
            if edge is None:
                continue
            curve = BRepAdaptor_Curve(edge)
            u0, u1 = curve.FirstParameter(), curve.LastParameter()
            steps = 1 if entity.kind == "line" else 32
            points = []
            for i in range(steps + 1):
                p = curve.Value(u0 + (u1 - u0) * i / steps)
                points.append((p.X(), p.Y(), p.Z()))
            out.append((eid, edge, points))
        if len(cache) > 64:
            cache.clear()
        cache[id(sketch)] = (key, out)
        return out

    def _reference_edge_at(self, x: int, y: int, with_source: bool = False):
        """The edge of a visible sketch (not the one being edited) under a
        click in the view, within a few pixels, or None; with
        ``with_source``, (edge, {"sketch": id, "entity": id}) to tie a
        projection of it to that line."""
        best, best_d = None, self.REFERENCE_PICK_PIXELS
        source = None
        for sketch in getattr(self.editor, "references", None) or []:
            for eid, edge, points in self._reference_edges(sketch):
                screen = [self.viewport.project(p) for p in points]
                for (ax, ay), (bx, by) in zip(screen, screen[1:]):
                    dx, dy = bx - ax, by - ay
                    span = dx * dx + dy * dy
                    t = 0.0 if span == 0 else max(0.0, min(1.0, (
                        (x - ax) * dx + (y - ay) * dy) / span))
                    d = math.hypot(x - (ax + t * dx), y - (ay + t * dy))
                    if d < best_d:
                        best, best_d = edge, d
                        source = {"sketch": self._feature_id_of_sketch(sketch),
                                  "entity": eid}
        if not with_source:
            return best
        return None if best is None else (best, source)

    def _plane_from_selected_face(self) -> None:
        """Build a work plane straight off the face that was right-clicked."""
        faces = self.viewport.selected_faces()
        if not faces:
            return
        self.start_work_plane()
        self.viewport.selected_faces = lambda f=faces[0]: [f]
        try:
            self._plane_tool_pressed()
        finally:
            del self.viewport.selected_faces
        if self._plane_base is not None:
            self.viewport.end_axis_drag()
            self._plane_drag_finished(10.0)

    # ------------------------------------------------------- the title bar

    def _place_tools(self) -> None:
        """The title bar's buttons where the settings have them."""
        from ..core import prefs as core_prefs
        self.ribbon.put_tools_below(
            self._custom_frame and core_prefs.prefs().tools_below)
        self.material_bar.set_balls(core_prefs.prefs().balls_only)

    def toggle_maximised(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def back_in_front(self) -> None:
        """Back from another program, perhaps another InventCraft that
        saved a part this assembly places: taken in, as on the way back
        from a tab.  In the middle of something, or on a sheet, the button
        says so and it waits."""
        try:
            self._sync_update_button()
            if self.in_assembly and not self.on_start_page \
                    and self.qat_update.isEnabled() and not self.in_place \
                    and self._active_dialog is None \
                    and self.assembly_ui.tool is None \
                    and self.assembly_ui.dialog is None \
                    and QtWidgets.QApplication.activeModalWidget() is None \
                    and QtWidgets.QApplication.mouseButtons() \
                    == QtCore.Qt.NoButton:
                self.local_update()
        except Exception:                               # noqa: BLE001
            pass

    def changeEvent(self, event: QtCore.QEvent) -> None:
        if event.type() == QtCore.QEvent.WindowStateChange:
            self.ribbon.set_maximised(self.isMaximized())
        elif (event.type() == QtCore.QEvent.ActivationChange
              and self.isActiveWindow()):
            self._raise_dialogs()
            QtCore.QTimer.singleShot(0, self.back_in_front)
        super().changeEvent(event)

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        if self._custom_frame and not self._frame_applied:
            self._frame_applied = True
            _frame.take_over(int(self.winId()))
            self._child_hits = _frame.install_child_filter(self)

    # how near the edge counts as the edge, for resizing, in pixels
    RESIZE_BORDER = 6

    def title_hit(self, global_pos: QtCore.QPoint) -> int:
        """What Windows should take a point of the window to be.

        An edge or a corner to resize by, the title row's empty space to
        drag the window by (and double click to maximise, and drag to an
        edge of the screen to snap), or the inside of the window.
        """
        pos = self.mapFromGlobal(global_pos)
        x, y, w = pos.x(), pos.y(), self.width()
        # the left, right and bottom borders are Windows' own, outside the
        # window; only the top one, where the caption was, is answered here
        if not self.isMaximized() and y < self.RESIZE_BORDER:
            b = self.RESIZE_BORDER * 2
            if x < b:
                return _frame.HT_TOPLEFT
            if x >= w - b:
                return _frame.HT_TOPRIGHT
            return _frame.HT_TOP
        bar = self.ribbon.title_bar
        inside = bar.mapFrom(self, pos)
        if bar.rect().contains(inside):
            child = bar.childAt(inside)
            if child is None or child in (self.ribbon.document_label,
                                          self.ribbon.logo):
                return _frame.HT_CAPTION
        return _frame.HT_CLIENT

    # -- files dropped from the Explorer

    def _files_to_place(self, mime) -> List[str]:
        """The parts, assemblies, STEP and IGES files and ZIPs among the
        files being dragged, where an assembly is open to take them, and in
        sight: behind Home it is still the one open."""
        from ..core import dropped
        if not mime.hasUrls() or self.in_part or self.on_start_page \
                or self.assembly_ui.document is None:
            return []
        return [path for path in (u.toLocalFile() for u in mime.urls()
                                  if u.isLocalFile())
                if dropped.taken(path)]

    def _copies_at(self, event):
        """Components on their way out of this window's assembly tree, and
        the pixel of the view they are over; None for anything else."""
        from .assembly_browser import COPIES
        if self.in_part or self.assembly_ui.document is None \
                or event.source() is not self.assembly_ui.browser \
                or not event.mimeData().hasFormat(COPIES):
            return None
        at = self.viewport.mapFrom(self, event.position().toPoint())
        if not self.viewport.rect().contains(at):
            return None
        ids = bytes(event.mimeData().data(COPIES)).decode("ascii")
        return [int(i) for i in ids.split(",")], (at.x(), at.y())

    def dragEnterEvent(self, event) -> None:            # noqa: N802
        from .assembly_browser import COPIES
        if event.mimeData().hasFormat(COPIES):
            # taken in everywhere, or the moves over the view never come
            event.setDropAction(QtCore.Qt.CopyAction)
            event.setAccepted(event.type() == QtCore.QEvent.DragEnter
                              or self._copies_at(event) is not None)
        elif self._files_to_place(event.mimeData()):
            event.setDropAction(QtCore.Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event) -> None:                 # noqa: N802
        copies = self._copies_at(event)
        if copies is not None:
            event.setDropAction(QtCore.Qt.CopyAction)
            event.accept()
            QtCore.QTimer.singleShot(
                0, lambda: self.assembly_ui.copy_onto(*copies))
            return
        paths = self._files_to_place(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.setDropAction(QtCore.Qt.CopyAction)
        event.accept()
        view = self.viewport
        at = view.mapFrom(self, event.position().toPoint())
        spot = (at.x(), at.y()) if view.rect().contains(at) else None
        self.activateWindow()
        # once the Explorer has its answer: it waits for this to return
        QtCore.QTimer.singleShot(
            0, lambda: self.assembly_ui.drop_files(paths, at=spot))

    def nativeEvent(self, event_type, message):
        if self._custom_frame:
            handled = _frame.handle(self, message)
            if handled is not None:
                return True, handled
        return super().nativeEvent(event_type, message)

    def restart_app(self) -> bool:
        """Start InventCraft again: what a new colour scheme or language
        waits for.  Unsaved work is asked about first, and Cancel keeps
        this window as it is."""
        if not self._confirm_discard():
            return False
        if getattr(sys, "frozen", False):
            program, args = sys.executable, sys.argv[1:]
        else:
            program, args = sys.executable, list(sys.argv)
        if not QtCore.QProcess.startDetached(program, args, os.getcwd()):
            QtWidgets.QMessageBox.warning(
                self, "Restart InventCraft",
                "InventCraft could not be started again. Close it and "
                "open it as usual.")
            return False
        # asked already, above: closing must not ask a second time
        self._closing_for_update = True
        self.close()
        return True

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._closing:
            # asked already: a second question over the first one helps
            # nobody, and the system can ask to close again any time
            event.ignore()
            return
        self._closing = True
        try:
            self._close_if_wanted(event)
        finally:
            self._closing = False

    def _close_if_wanted(self, event) -> None:
        # Restarting for an update has already asked about unsaved work,
        # and asking twice would be its own small insult.
        if self._closing_for_update or self._confirm_discard():
            if getattr(self, "chat_panel", None) is not None:
                self.chat_panel.close_talk()
            self.free.leave()
            self.agent_bridge.shutdown()
            if getattr(self, "agent_network", None) is not None:
                self.agent_network.stop()
            self.spacemouse.stop()
            self.recovery.finish()
            event.accept()
        else:
            event.ignore()


def _weld():
    from . import weld_ui
    return weld_ui


def _manufacture():
    from . import manufacture_ui
    return manufacture_ui


def _printjoints():
    from ..core import printjoints
    return printjoints
