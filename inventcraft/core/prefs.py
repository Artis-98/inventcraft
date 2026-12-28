"""Who is using this, and how they want it to look.

Two unrelated-looking things live in one file for one reason: both belong
to the person, not to the document.  A part carries the name of whoever
designed it because that is a fact about the part; the colour of the
background is a fact about the person looking at it, and it has no
business being saved into a file somebody else will open.

So this is the user's own corner: a small JSON file next to their own
materials, outside the installation, which an update replaces wholesale
and must never touch.

It deliberately holds no credentials.  Nothing here talks to a server, and
a store of secrets with nothing to unlock is a liability rather than a
feature.  If something ever does need one, it goes in the operating
system's keyring, not in a plain file beside the preferences.
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import levels, workspaces

APP_FOLDER = "InventCraft"
ORG_FOLDER = "IITEG"
FILE_NAME = "preferences.json"

# the appearance keys the Display page is allowed to set, which is a short
# list on purpose: these are the ones somebody actually wants to change
COLOUR_KEYS = (
    "bg_top", "bg_bottom",
    "sketch_line", "sketch_free", "sketch_construction",
)


# how the view orbits under the mouse: freely about any axis, or as a
# turntable that spins about Z and keeps Z pointing up the screen
ORBIT_FREE = "free"
ORBIT_TURNTABLE = "turntable"
ORBITS = (ORBIT_FREE, ORBIT_TURNTABLE)

# what the mouse turns the view about: the middle of the model, or the
# point of it that was under the cursor
ABOUT_MODEL = "model"
ABOUT_CURSOR = "cursor"

# the smallest and the biggest view cube to be had, in per cent of the usual
CUBE_PERCENT = (60, 200)
# and how slow and fast the wheel may zoom, in percent of the usual
ZOOM_SPEED = (10, 300)

# the colour schemes, by the names ui.theme knows them by: the logo's four,
# Midnight Navy the default
THEME_MIDNIGHT = "midnight"
THEME_COPPER = "copper"
THEME_CHARCOAL = "charcoal"
THEME_OLIVE = "olive"
THEME_SLATE = "slate"
# each also in a super light version, "<name>_light"
THEMES = (THEME_MIDNIGHT + "_light", THEME_MIDNIGHT,
          THEME_COPPER + "_light", THEME_COPPER,
          THEME_CHARCOAL + "_light", THEME_CHARCOAL,
          THEME_OLIVE + "_light", THEME_OLIVE,
          THEME_SLATE + "_light", THEME_SLATE)
# each colour also following the system: its light version while Windows
# (or the desktop) is light, its dark one while it is dark
SYSTEM_SUFFIX = "_system"
THEMES = THEMES + tuple(t + SYSTEM_SUFFIX for t in (
    THEME_MIDNIGHT, THEME_COPPER, THEME_CHARCOAL, THEME_OLIVE, THEME_SLATE))
# Midnight Navy Light, for everybody who has not chosen otherwise
DEFAULT_THEME = THEME_MIDNIGHT + "_light"
# the two schemes before 0.3.8, and where a file that chose one goes now:
# the amber light one was only ever the default, the dark one is Charcoal
THEME_LIGHT = "light"
THEME_DARK = "dark"
FORMER_THEMES = {THEME_LIGHT: DEFAULT_THEME, THEME_DARK: THEME_CHARCOAL}
THEMES_VERSION = 2

# Which mouse button turns the view and which slides it; the wheel always
# zooms.  "shift_middle" is the wheel held down with Shift, Inventor's
# orbit.  A left button drag that navigates still leaves a plain click
# selecting, and the selection box moves to Shift and the left button.
MOUSE_LEFT = "left"
MOUSE_MIDDLE = "middle"
MOUSE_SHIFT_MIDDLE = "shift_middle"
MOUSE_CTRL_MIDDLE = "ctrl_middle"
MOUSE_RIGHT = "right"
ORBIT_BUTTONS = (MOUSE_RIGHT, MOUSE_SHIFT_MIDDLE, MOUSE_MIDDLE, MOUSE_LEFT)
PAN_BUTTONS = (MOUSE_MIDDLE, MOUSE_LEFT, MOUSE_RIGHT, MOUSE_CTRL_MIDDLE)
# the ready-made sets: (name, orbit, pan)
MOUSE_SCHEMES = (
    ("InventCraft", MOUSE_RIGHT, MOUSE_MIDDLE),
    ("Inventor", MOUSE_SHIFT_MIDDLE, MOUSE_MIDDLE),
    ("SolidWorks", MOUSE_MIDDLE, MOUSE_CTRL_MIDDLE),
    ("Pan with the left button", MOUSE_RIGHT, MOUSE_LEFT),
)


# the quick access buttons a title row starts without
QUICK_OFF = ("iso", "fit", "params", "measure")


def config_dir() -> str:
    """Where this machine keeps the user's own InventCraft files.

    Honours ``INVENTCRAFT_CONFIG_DIR`` so a test run cannot disturb the
    preferences of whoever is actually working in the application.
    """
    forced = os.environ.get("INVENTCRAFT_CONFIG_DIR")
    if forced:
        return forced
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if base:
        return os.path.join(base, ORG_FOLDER, APP_FOLDER)
    return os.path.join(os.path.expanduser("~"), ".config", APP_FOLDER.lower())


def config_path(name: str = FILE_NAME) -> str:
    return os.path.join(config_dir(), name)


# what "Size of text and buttons" offers, in percent
UI_SCALES = (100, 110, 125, 150, 175, 200)


@dataclass
class Preferences:
    """Everything the application remembers about its user."""

    # who they are.  Stamped onto new documents, and read by a title block.
    name: str = ""
    initials: str = ""
    company: str = ""
    # which colour scheme, and the colours they have changed in each:
    # theme colour name -> "#rrggbb".  Kept apart, so a dark backdrop
    # chosen for the dark scheme does not end up behind the light one.
    theme: str = DEFAULT_THEME
    colours: Dict[str, str] = field(default_factory=dict)        # dark
    light_colours: Dict[str, str] = field(default_factory=dict)
    # the other schemes' colours, by scheme
    theme_colours: Dict[str, Dict[str, str]] = field(default_factory=dict)
    # folders whose documents may run their icLogic without asking.  Kept
    # here, on this machine, because a file must never vouch for itself.
    trusted_folders: List[str] = field(default_factory=list)
    orbit: str = ORBIT_FREE
    orbit_about: str = ABOUT_MODEL
    # the view cube, in per cent of its usual size, or as big as suits the
    # size of the view
    cube_percent: int = 100
    cube_automatic: bool = False
    # the buttons of the title bar in a row of their own under it
    tools_below: bool = False
    # the material and the appearance there as a ball each, without names
    balls_only: bool = False
    # a click on a face marks the feature that made it in the tree
    click_marks_feature: bool = False
    # what a new part or assembly is drawn in
    units: str = "mm"
    # the SpaceMouse's speeds, deadzone and axis directions, as its
    # settings window last left them
    spacemouse: Dict[str, Any] = field(default_factory=dict)
    # the mouse: which button orbits, which pans, and which way the wheel
    # zooms
    mouse_orbit: str = MOUSE_RIGHT
    mouse_pan: str = MOUSE_MIDDLE
    zoom_reversed: bool = False
    # how far one notch of the wheel zooms, in percent of the usual
    zoom_speed: int = 100
    # how many of the files a save replaces are kept in OldVersions beside
    # it, as Inventor's setting is: 0 none, a negative number every one
    old_versions: int = 1
    # minutes between copies of unsaved work, for after a crash; 0 none
    recovery_minutes: int = 1
    # how big the whole window is drawn, in percent, on top of what the
    # system's own display scale says
    ui_scale: int = 100
    # keyboard shortcuts somebody changed: command -> keys ("" for none);
    # see ui.shortcuts for the commands and their defaults
    shortcuts: Dict[str, str] = field(default_factory=dict)
    # Inventor's Templates folder (Application Options, File): one place
    # for every new part, assembly and drawing's templates, a shared
    # drive's folder so the whole company starts from the same title block
    templates_folder: str = ""
    # the window's language, a code with a table in ui/assets/lang
    language: str = "en"
    # your own folders in Place from Library: parts, assemblies and STEP
    # files, browsed there like the standard ones
    library_folders: List[str] = field(default_factory=list)
    # the standards bodies the library's Standards filter hides: ISO, DIN
    hidden_standards: List[str] = field(default_factory=list)
    # whether AI agents may drive the open documents through the MCP bridge
    # (ui/agent_bridge.py). Off until the person turns it on, and it is a
    # fact about this person, so it is never written into a document.
    allow_agents: bool = False
    # the Claude model the AI Chat asks (chat/session.py); "" is its own
    # choice. The key itself is never here: see chat/keys.py
    chat_model: str = ""
    # Sketch (Application Options): which constraints drawing adds on its
    # own, each its own switch (FreeCAD #21761), and whether editing a
    # sketch swings the view square onto it (FreeCAD #12895)
    sketch_auto: Dict[str, bool] = field(default_factory=dict)
    sketch_look_at: bool = True
    # ask before finishing a sketch to save or close its document
    ask_leaving_sketch: bool = True
    # Inventor's "Autoproject edges for sketch creation and edit"
    sketch_autoproject: bool = False
    # Dimension takes an edge of the part with nothing projected for it
    dimension_to_edges: bool = False
    # an angle between two faces that look at each other reads how far open
    # they are, 25 and not Inventor's 155
    angle_as_opening: bool = False
    # the keys of the sketch tools start the variant last used
    keys_last_variant: bool = False
    # a new feature takes every closed outline of the sketch, not only
    # the one that is alone in it
    outlines_all: bool = False
    sketch_minimum_rotation: bool = True
    # the title row: whether the command search stays open there, and the
    # quick access buttons left off it, which are all on the ribbon as well
    search_open: bool = False
    # New shows three cards instead of the Templates folder
    new_basic: bool = False
    # the template a new file starts from, by name, when it is not the
    # standard one: "drawing/mm" -> "Escola A3" (templates.default_for)
    default_templates: Dict[str, str] = field(default_factory=dict)
    quick_off: List[str] = field(default_factory=lambda: list(QUICK_OFF))
    # View, Centre of Gravity: its mark shown on whatever is open, kept on
    # through edits and from one session to the next
    show_cog: bool = False
    # how Measure writes its numbers: "decimals", "angle" and the second
    # unit beside them, "dual"
    measure: Dict[str, Any] = field(default_factory=dict)
    # which tabs and panels the ribbon shows: a trade's workspace, "" until
    # one is picked, and what was shown or hidden in each by hand; see
    # workspaces.py
    workspace: str = ""
    # Simple, Advanced or Expert: how much of it shows; see levels.py
    level: str = levels.EXPERT
    # workspaces somebody made, and the commands put on the tabs of each
    workspaces_own: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    workspace_commands: Dict[str, Dict[str, List[Dict[str, Any]]]] = field(
        default_factory=dict)
    workspace_changes: Dict[str, Dict[str, bool]] = field(
        default_factory=dict)

    def auto(self, kind: str) -> bool:
        """Whether drawing adds this kind of constraint by itself:
        "hv", "coincident", "midpoint" or "on_curve"."""
        return bool(self.sketch_auto.get(kind, True))

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "initials": self.initials,
                "company": self.company, "theme": self.theme,
                "colours": dict(self.colours),
                "light_colours": dict(self.light_colours),
                "theme_colours": {k: dict(v) for k, v in
                                  self.theme_colours.items()},
                "themes_version": THEMES_VERSION,
                "trusted_folders": list(self.trusted_folders),
                "orbit": self.orbit, "orbit_about": self.orbit_about,
                "cube_percent": self.cube_percent,
                "cube_automatic": self.cube_automatic,
                "tools_below": self.tools_below,
                "balls_only": self.balls_only,
                "click_marks_feature": self.click_marks_feature,
                "units": self.units,
                "spacemouse": dict(self.spacemouse),
                "mouse_orbit": self.mouse_orbit,
                "mouse_pan": self.mouse_pan,
                "zoom_reversed": self.zoom_reversed,
                "zoom_speed": self.zoom_speed,
                "old_versions": self.old_versions,
                "recovery_minutes": self.recovery_minutes,
                "ui_scale": self.ui_scale,
                "shortcuts": dict(self.shortcuts),
                "templates_folder": self.templates_folder,
                "language": self.language,
                "library_folders": list(self.library_folders),
                "hidden_standards": list(self.hidden_standards),
                "allow_agents": self.allow_agents,
                "chat_model": self.chat_model,
                "sketch_auto": dict(self.sketch_auto),
                "sketch_look_at": self.sketch_look_at,
                "ask_leaving_sketch": self.ask_leaving_sketch,
                "sketch_autoproject": self.sketch_autoproject,
                "dimension_to_edges": self.dimension_to_edges,
                "angle_as_opening": self.angle_as_opening,
                "keys_last_variant": self.keys_last_variant,
                "outlines_all": self.outlines_all,
                "sketch_minimum_rotation": self.sketch_minimum_rotation,
                "search_open": self.search_open,
                "new_basic": self.new_basic,
                "default_templates": dict(self.default_templates),
                "quick_off": list(self.quick_off),
                "measure": dict(self.measure),
                "show_cog": self.show_cog, "workspace": self.workspace,
                "level": self.level,
                "workspaces_own": copy.deepcopy(self.workspaces_own),
                "workspace_commands": copy.deepcopy(self.workspace_commands),
                "workspace_changes": {
                    k: dict(v) for k, v in self.workspace_changes.items()}}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Preferences":
        colours = data.get("colours") or {}
        light = data.get("light_colours") or {}
        others = data.get("theme_colours")
        others = others if isinstance(others, dict) else {}
        theme = str(data.get("theme") or "")
        theme = FORMER_THEMES.get(theme, theme)
        if theme not in THEMES:
            theme = DEFAULT_THEME
        return cls(
            name=str(data.get("name", "")),
            initials=str(data.get("initials", "")),
            company=str(data.get("company", "")),
            theme=theme,
            theme_colours={
                str(name): {str(k): str(v) for k, v in values.items()
                            if k in COLOUR_KEYS and _is_colour(v)}
                for name, values in others.items()
                if name in THEMES and isinstance(values, dict)},
            colours={str(k): str(v) for k, v in colours.items()
                     if k in COLOUR_KEYS and _is_colour(v)},
            light_colours={str(k): str(v) for k, v in light.items()
                           if k in COLOUR_KEYS and _is_colour(v)},
            trusted_folders=[str(f) for f in
                             data.get("trusted_folders", []) or [] if f],
            cube_percent=_percent(data.get("cube_percent")),
            cube_automatic=bool(data.get("cube_automatic", False)),
            tools_below=bool(data.get("tools_below", False)),
            balls_only=bool(data.get("balls_only", False)),
            click_marks_feature=data.get("click_marks_feature") is True,
            orbit=(str(data.get("orbit")) if data.get("orbit") in ORBITS
                   else ORBIT_FREE),
            orbit_about=(ABOUT_CURSOR
                         if data.get("orbit_about") == ABOUT_CURSOR
                         else ABOUT_MODEL),
            units=_units(data.get("units")),
            spacemouse=(dict(data.get("spacemouse"))
                        if isinstance(data.get("spacemouse"), dict) else {}),
            mouse_orbit=(str(data.get("mouse_orbit"))
                         if data.get("mouse_orbit") in ORBIT_BUTTONS
                         else MOUSE_RIGHT),
            mouse_pan=(str(data.get("mouse_pan"))
                       if data.get("mouse_pan") in PAN_BUTTONS
                       and data.get("mouse_pan") != data.get("mouse_orbit")
                       else MOUSE_MIDDLE),
            zoom_reversed=bool(data.get("zoom_reversed", False)),
            zoom_speed=_zoom_speed(data.get("zoom_speed")),
            templates_folder=str(data.get("templates_folder") or ""),
            language=str(data.get("language") or "en"),
            library_folders=[str(f) for f in
                             data.get("library_folders") or [] if f]
            if isinstance(data.get("library_folders"), list) else [],
            hidden_standards=[str(f) for f in
                              data.get("hidden_standards") or [] if f]
            if isinstance(data.get("hidden_standards"), list) else [],
            allow_agents=data.get("allow_agents") is True,
            chat_model=str(data.get("chat_model") or ""),
            sketch_auto={str(k): bool(v) for k, v in
                         (data.get("sketch_auto") or {}).items()
                         if k in ("hv", "coincident", "midpoint",
                                  "on_curve")},
            sketch_look_at=data.get("sketch_look_at") is not False,
            ask_leaving_sketch=data.get("ask_leaving_sketch") is not False,
            sketch_autoproject=data.get("sketch_autoproject") is True,
            dimension_to_edges=data.get("dimension_to_edges") is True,
            angle_as_opening=data.get("angle_as_opening") is True,
            keys_last_variant=data.get("keys_last_variant") is True,
            outlines_all=data.get("outlines_all") is True,
            sketch_minimum_rotation=data.get("sketch_minimum_rotation") is not False,
            search_open=data.get("search_open") is True,
            new_basic=data.get("new_basic") is True,
            default_templates={
                str(k): str(v) for k, v in
                data["default_templates"].items() if v}
            if isinstance(data.get("default_templates"), dict) else {},
            quick_off=[str(k) for k in data["quick_off"]]
            if isinstance(data.get("quick_off"), list) else list(QUICK_OFF),
            show_cog=bool(data.get("show_cog", False)),
            measure=dict(data["measure"])
            if isinstance(data.get("measure"), dict) else {},
            workspace=str(data.get("workspace") or ""),
            level=levels.read(data.get("level")),
            workspaces_own=workspaces.read_own(data.get("workspaces_own")),
            workspace_commands=workspaces.read_commands(
                data.get("workspace_commands")),
            workspace_changes={
                str(k): {str(p): bool(on) for p, on in v.items()}
                for k, v in (data.get("workspace_changes") or {}).items()
                if isinstance(v, dict)}
            if isinstance(data.get("workspace_changes"), dict) else {},
            old_versions=_count(data.get("old_versions"), 1),
            recovery_minutes=max(0, _count(data.get("recovery_minutes"), 1)),
            ui_scale=min(UI_SCALES, key=lambda s: abs(
                s - _count(data.get("ui_scale"), 100))),
            shortcuts={str(k): str(v) for k, v in
                       (data.get("shortcuts") or {}).items()
                       if isinstance(v, str)}
            if isinstance(data.get("shortcuts"), dict) else {})

    def colours_for(self, theme: str) -> Dict[str, str]:
        """The colours changed in one scheme."""
        # Charcoal is the dark scheme's successor, so it has its colours
        if theme == THEME_LIGHT:
            return self.light_colours
        if theme in (THEME_DARK, THEME_CHARCOAL):
            return self.colours
        return self.theme_colours.get(theme, {})

    def set_colours_for(self, theme: str, colours: Dict[str, str]) -> None:
        if theme == THEME_LIGHT:
            self.light_colours = dict(colours)
        elif theme in (THEME_DARK, THEME_CHARCOAL):
            self.colours = dict(colours)
        else:
            self.theme_colours[theme] = dict(colours)

    def stamp(self, properties: Dict[str, str],
              key: str = "Designer") -> Dict[str, str]:
        """Fill in the fields a new document should already know.

        Only the blank ones: a document that says who drew it is stating a
        fact, and opening it on somebody else's machine does not change
        who that was.
        """
        if self.name and not properties.get(key):
            properties[key] = self.name
        if self.company and not properties.get("Company"):
            properties["Company"] = self.company
        return properties

    def save(self, path: str = "") -> str:
        target = path or _writable_path()
        os.makedirs(os.path.dirname(target), exist_ok=True)
        data = self.to_dict()
        data["written_by"] = _running_version()
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        return target


def _percent(value) -> int:
    """The view cube's size as written, kept within what can be had."""
    low, high = CUBE_PERCENT
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError):
        return 100


def _zoom_speed(value) -> int:
    low, high = ZOOM_SPEED
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError):
        return 100


def _units(value: Any) -> str:
    from .units import LENGTHS
    return str(value) if value in LENGTHS else "mm"


def _count(value: Any, default: int) -> int:
    try:
        return max(-1, min(999, int(value)))
    except (TypeError, ValueError):
        return default


def _is_colour(value: Any) -> bool:
    text = str(value)
    return (len(text) == 7 and text.startswith("#")
            and all(c in "0123456789abcdefABCDEF" for c in text[1:]))


# --------------------------------------------------------------------------
# settings per version (FreeCAD #16926): one file shared by every version,
# with a copy kept per version so running an older one beside a newer one
# never breaks either
# --------------------------------------------------------------------------


def _running_version() -> str:
    try:
        from .. import __version__
        return str(__version__)
    except Exception:
        return "0"


def _release(text: str) -> tuple:
    """"0.5.5" as (0, 5): settings change between releases, not patches."""
    parts = []
    for piece in str(text or "0").split(".")[:2]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts + [0] * (2 - len(parts)))


def version_copy_path(release: tuple) -> str:
    """Where one release keeps its own copy of the preferences."""
    return config_path("preferences-%d.%d.json" % release)


def _written_by(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as handle:
            return str(json.load(handle).get("written_by") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def _writable_path() -> str:
    """The file this version saves to: the shared one, unless a newer
    version has written it, in which case this version's own copy."""
    shared = config_path()
    mine = _release(_running_version())
    if (os.path.exists(shared)
            and _release(_written_by(shared)) > mine):
        return version_copy_path(mine)
    return shared


def _keep_older_copy(shared: str) -> None:
    """A newer version opening settings an older one wrote first keeps
    them as the older version's own copy, so going back finds them."""
    written = _written_by(shared) or "0.5"
    older = _release(written)
    if older >= _release(_running_version()):
        return
    copy = version_copy_path(older)
    if not os.path.exists(copy):
        try:
            import shutil
            shutil.copyfile(shared, copy)
        except OSError:
            pass


def kept() -> bool:
    """Whether this person has preferences yet: not on a first start."""
    return os.path.exists(config_path()) or os.path.exists(_writable_path())


def load(path: str = "") -> Preferences:
    """Read the file, or hand back the defaults if there is not one yet."""
    target = path
    if not target:
        shared = config_path()
        target = _writable_path()
        if target == shared and os.path.exists(shared):
            _keep_older_copy(shared)
        elif not os.path.exists(target):
            # an older version with no copy of its own yet starts from what
            # the newer one wrote, and saves to its own copy from then on
            target = shared
    if not os.path.exists(target):
        return Preferences()
    try:
        with open(target, encoding="utf-8") as handle:
            return Preferences.from_dict(json.load(handle))
    except (OSError, ValueError):
        # a corrupt preferences file is not worth refusing to start over
        return Preferences()


_PREFS: Optional[Preferences] = None


def prefs() -> Preferences:
    """The one set of preferences the application is running with."""
    global _PREFS
    if _PREFS is None:
        _PREFS = load()
    return _PREFS


def reset() -> None:
    """Forget them, so the next ask re-reads the file.  For tests, and for
    the moment the Preferences window writes a new one."""
    global _PREFS
    _PREFS = None
