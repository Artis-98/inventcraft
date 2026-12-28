"""Colour palette and application stylesheet."""

from __future__ import annotations

import os
import re
import sys
from typing import Any, Dict, Optional

from PySide6 import QtCore, QtGui

from ..core import prefs as user_prefs


def _linear(hex_colour: str):
    """An sRGB colour as the linear light the 3D view wants it in."""
    out = []
    for i in (1, 3, 5):
        c = int(hex_colour[i:i + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.04045
                   else ((c + 0.055) / 1.055) ** 2.4)
    return tuple(round(v, 4) for v in out)


def _screen(hex_colour: str) -> str:
    """The value that shows as this colour once the 3D view has had it.

    The view takes a colour as linear light and brightens it on the way to
    the screen, so a mid green typed in comes out pastel and dark ink comes
    out grey.  On a dark backdrop that is what InventCraft was tuned with; on the
    light one the sketch has to read as ink, so its colours are written as
    the screen should show them and stored as what the view wants.
    """
    return "#%02x%02x%02x" % tuple(
        int(round(v * 255)) for v in _linear(hex_colour))


def shown(colour: str) -> str:
    """One of the 3D view's colours as the view shows it, for the same
    colour in a panel."""
    out = []
    for i in (1, 3, 5):
        v = int(colour[i:i + 2], 16) / 255.0
        out.append(v * 12.92 if v <= 0.0031308
                   else 1.055 * v ** (1 / 2.4) - 0.055)
    return "#%02x%02x%02x" % tuple(int(round(v * 255)) for v in out)


# InventCraft's own scheme: white chrome, dark text, and the beaver's amber
# for whatever is picked, checked or in focus.  The 3D view is a white to
# cool grey wash, as Inventor's light one, so a sketch is drawn in dark
# ink and a part keeps its black edges.
LIGHT = {
    "window": "#f4f4f2",
    "ribbon": "#fbfbfa",
    "ribbon_tab": "#ececea",
    "ribbon_tab_active": "#fbfbfa",
    # the tab in front filled, the line round the ribbon and the File
    # button, for a scheme that has them of their own; empty, the tab is the
    # ribbon's colour over an accent line and File is the accent
    "tab_fill": "",
    "on_tab_fill": "",
    "ribbon_line": "",
    "file_button": "",
    "file_hover": "",
    "on_file": "",
    # the lines between the groups of the ribbon and under it, and the
    # status bar's ground; empty, the border's colour and the tab strip's
    "divide": "",
    "status_bar": "",
    "panel": "#f8f8f6",
    "panel_alt": "#ebebe8",
    "border": "#d6d6d1",
    "border_light": "#bebeb8",
    "text": "#20242a",
    "text_dim": "#646b73",
    "text_bright": "#000000",
    "text_disabled": "#a4a9af",
    "field_disabled": "#ececea",
    "button_disabled": "#efefec",
    "hover_overlay": "rgba(0, 0, 0, 0.07)",
    "tree_hidden": "#a0a6ad",
    "tree_faint": "#8f969d",
    "accent": "#d5a129",
    "accent_dark": "#c48f1b",
    "accent_soft": "#f5e5bc",
    "on_accent": "#1c1a14",
    "error": "#c8303e",
    "warn": "#b06f12",
    "ok": "#2c8a3c",
    "sketch_line": _screen("#1c2229"),
    "sketch_free": _screen("#6a4fd8"),
    "sketch_construction": _screen("#7c8691"),
    # lines projected from the model, set apart as Inventor sets them in
    # yellow (GitHub #48): a deep gold, to read on a light background
    "sketch_projected": _screen("#b8860b"),
    "sketch_ground": _screen("#23944f"),
    # the two lines through the origin, from edge to edge of the view
    "sketch_axis": _screen("#2b333d"),
    "sketch_dim": _screen("#157a53"),
    "sketch_selected": _screen("#d08a00"),
    "sketch_hover": _screen("#14a058"),
    "sketch_picked": _screen("#1f6fd1"),
    "sketch_drag": _screen("#d08a00"),
    "sketch_magnet": _screen("#14a058"),
    "sketch_fixed": _screen("#2f8a3a"),
    "sketch_preview": _screen("#6f7c8a"),
    "sketch_reference": _screen("#7a8591"),
    "sketch_reference_dim": _screen("#5f6b78"),
    # what the view draws to be read: an extrude's arrow, a measurement
    "annotation": _screen("#a96a00"),
    "axis_label": _screen("#3a434d"),
    "cube_box": "#eef1f4",
    "cube_text": _screen("#2b333d"),
    "cube_line": _screen("#7a8693"),
    "cube_hover": _screen("#a9d1f5"),
    "cube_button": "#000000",
    # the house, the menu's arrow and the turning arrows round the cube
    "cube_icon": _screen("#cbd6e2"),
    "cube_icon_line": _screen("#7f8fa3"),
    "cube_axis_label": _screen("#2b333d"),
    "wordmark": "#20242a",
    "origin_mark": _screen("#2b333d"),
    "bg_top": _linear("#f8f9fa"),
    "bg_bottom": _linear("#c4ccd5"),
    "material": (0.700, 0.704, 0.708),
    # a dark slate, not black: crisper and less heavy on a light backdrop
    "material_edge": _linear("#26303b"),
    # a surface, told from a solid at a glance
    "surface": "#7fa8c9",
    "highlight": _linear("#e8a020"),
    "preselect": (0.050, 0.350, 1.000),
    "paper_selected": "#5b6b7d",
}

# The dark scheme InventCraft shipped until 0.3.0, kept as it was.
DARK = {
    "window": "#1e2124",
    "ribbon": "#2a2e32",
    "ribbon_tab": "#212528",
    "ribbon_tab_active": "#2a2e32",
    "tab_fill": "",
    "on_tab_fill": "",
    "ribbon_line": "",
    "file_button": "",
    "file_hover": "",
    "on_file": "",
    "panel": "#24282c",
    "panel_alt": "#2e3338",
    "border": "#3a4046",
    "border_light": "#4b535b",
    "text": "#dfe3e8",
    "text_dim": "#98a1aa",
    "text_bright": "#ffffff",
    "text_disabled": "#5b636c",
    "field_disabled": "#24272b",
    "button_disabled": "#262a2e",
    "hover_overlay": "rgba(255, 255, 255, 0.10)",
    "tree_hidden": "#5d656e",
    "tree_faint": "#666e78",
    "accent": "#c2ccd8",
    "accent_dark": "#9aa7b6",
    "accent_soft": "#3d4854",
    "on_accent": "#171a20",
    "error": "#e05561",
    "warn": "#e0a355",
    "ok": "#69c26b",
    # as Inventor's dark scheme shows them, over the backdrop and over a
    # grey part alike: typed in plain they came out pastel, and a sketch
    # on a face was hard to see
    "sketch_line": "#ffffff",
    "sketch_free": _screen("#a766ff"),
    "sketch_construction": "#ffffff",
    "sketch_projected": _screen("#e9e900"),
    "sketch_ground": "#67d08a",
    "sketch_axis": "#aeb7c2",
    "sketch_dim": _screen("#00b92f"),
    "sketch_selected": _screen("#ffcc00"),
    "sketch_hover": "#4ee08a",
    "sketch_picked": "#2f7fd6",
    "sketch_drag": _screen("#ffcc00"),
    "sketch_magnet": "#4ee08a",
    "sketch_fixed": "#67b96a",
    "sketch_preview": "#ffffff",
    "sketch_reference": _screen("#7f8894"),
    "sketch_reference_dim": _screen("#7f8894"),
    "annotation": "#ffcf4d",
    "axis_label": "#c8d0da",
    "cube_box": "#e4e7eb",
    "cube_text": _screen("#2b333d"),
    "cube_line": _screen("#5b6570"),
    "cube_hover": _screen("#a9d1f5"),
    "cube_button": "#ffffff",
    "cube_icon": _screen("#8f98a3"),
    "cube_icon_line": _screen("#b4bcc6"),
    "cube_axis_label": "#ffff00",
    "wordmark": "#d5dee8",
    "origin_mark": "#e8ecef",
    "bg_top": (0.0545, 0.0648, 0.0844),
    "bg_bottom": (0.0130, 0.0152, 0.0194),
    "material": (0.835, 0.839, 0.843),
    "material_edge": (0.0, 0.0, 0.0),
    "surface": "#6f9cc0",
    "highlight": (1.000, 0.812, 0.302),
    "preselect": (0.050, 0.350, 1.000),
    "paper_selected": "#5b6b7d",
}

# Midnight Navy, the logo's #263A64: navy chrome with a steel blue accent,
# and a navy wash behind the model. The default since 0.3.8.
MIDNIGHT = dict(DARK, **{
    "window": "#121a2b",
    "ribbon": "#1a2540",
    "ribbon_tab": "#141d31",
    "ribbon_tab_active": "#1a2540",
    "panel": "#161f35",
    "panel_alt": "#1f2b48",
    "border": "#2b3a5c",
    "border_light": "#3b4c72",
    "text": "#e2e8f3",
    "text_dim": "#93a1bb",
    "text_disabled": "#56637d",
    "field_disabled": "#172036",
    "button_disabled": "#18213a",
    "hover_overlay": "rgba(255, 255, 255, 0.09)",
    "tree_hidden": "#5a6782",
    "tree_faint": "#65728d",
    "accent": "#7fa6ec",
    "accent_dark": "#5b84d0",
    "accent_soft": "#2b4373",
    "on_accent": "#0d1426",
    "axis_label": "#c9d3e6",
    "wordmark": "#dbe4f2",
    "bg_top": _linear("#33497a"),
    "bg_bottom": _linear("#0c1322"),
    "paper_selected": "#4d6290",
})

# Copper Rust, #A8563C: warm dark chrome, a copper accent.
COPPER = dict(DARK, **{
    "window": "#1c1512",
    "ribbon": "#291d18",
    "ribbon_tab": "#211814",
    "ribbon_tab_active": "#291d18",
    "panel": "#241a16",
    "panel_alt": "#33241e",
    "border": "#46322a",
    "border_light": "#5b4236",
    "text": "#f0e6e1",
    "text_dim": "#b49c91",
    "text_disabled": "#6d5a52",
    "field_disabled": "#221814",
    "button_disabled": "#241a16",
    "tree_hidden": "#76625a",
    "tree_faint": "#806b62",
    "accent": "#e08c6a",
    "accent_dark": "#c0694a",
    "accent_soft": "#5a3427",
    "on_accent": "#1c100b",
    "axis_label": "#e6d2c8",
    "wordmark": "#f0dcd2",
    "bg_top": _linear("#6a3b2c"),
    "bg_bottom": _linear("#140d0b"),
    "paper_selected": "#8a5a48",
})

# Charcoal, #424A50: neutral dark grey with a cool silver accent. It takes
# the place of the dark scheme InventCraft had, and whoever chose that gets it.
CHARCOAL = dict(DARK, **{
    "window": "#1b1e20",
    "ribbon": "#262b2e",
    "ribbon_tab": "#1f2326",
    "ribbon_tab_active": "#262b2e",
    "panel": "#212528",
    "panel_alt": "#2d3236",
    "border": "#3a4146",
    "border_light": "#4b5359",
    "accent": "#a6b6c2",
    "accent_dark": "#84949f",
    "accent_soft": "#3c454b",
    "on_accent": "#14181b",
    "bg_top": _linear("#4a5359"),
    "bg_bottom": _linear("#111315"),
})

# Olive Moss, #6C773E: dark green-brown chrome, a moss accent.
OLIVE = dict(DARK, **{
    "window": "#171a10",
    "ribbon": "#222617",
    "ribbon_tab": "#1b1e12",
    "ribbon_tab_active": "#222617",
    "panel": "#1d2114",
    "panel_alt": "#2a2f1d",
    "border": "#3a4128",
    "border_light": "#4c5534",
    "text": "#e9ecdf",
    "text_dim": "#a4ab8e",
    "text_disabled": "#5f6650",
    "field_disabled": "#1b1e12",
    "button_disabled": "#1d2114",
    "tree_hidden": "#6a7158",
    "tree_faint": "#747b62",
    "accent": "#b6c574",
    "accent_dark": "#8e9c51",
    "accent_soft": "#414a26",
    "on_accent": "#141708",
    "axis_label": "#d9dec8",
    "wordmark": "#e3e8d2",
    "bg_top": _linear("#4a532f"),
    "bg_bottom": _linear("#0e100a"),
    "paper_selected": "#6f7a48",
})

# Slate Blue, #3B4453: the blue-grey dark chrome Inventor users come from,
# lighter than the others, with a flat backdrop and a sky blue accent.
SLATE = dict(DARK, **{
    "window": "#222933",
    "ribbon": "#3b4453",
    "ribbon_tab": "#222933",
    "ribbon_tab_active": "#3b4453",
    "panel": "#3b4453",
    "panel_alt": "#475264",
    "border": "#2b3340",
    "divide": "#1e252e",
    "status_bar": "#2e3540",
    "border_light": "#5b677b",
    "text": "#eceff4",
    "text_dim": "#b3bccb",
    "text_disabled": "#7b8698",
    "field_disabled": "#343c4a",
    "button_disabled": "#373f4e",
    "tree_hidden": "#8390a4",
    "tree_faint": "#8d99ac",
    "accent": "#6bb3ee",
    "accent_dark": "#4a93cf",
    "accent_soft": "#35597a",
    "on_accent": "#14202c",
    "axis_label": "#d3dae5",
    "wordmark": "#e6ebf3",
    "bg_top": _linear("#3a4150"),
    "bg_bottom": _linear("#303744"),
    "paper_selected": "#5a7fa3",
})

# Every scheme, by the name kept in the preferences. Four of those offered
# are the logo's colours; "light" and "dark" are the two the earlier versions
# had, kept underneath as what the others are made from.
THEMES = {"midnight": MIDNIGHT, "copper": COPPER, "charcoal": CHARCOAL,
          "olive": OLIVE, "slate": SLATE, "light": LIGHT, "dark": DARK}
# as the Preferences list shows them
THEME_NAMES = {"midnight": "Midnight Navy", "copper": "Copper Rust",
               "charcoal": "Charcoal", "olive": "Olive Moss",
               "slate": "Slate Blue", "light": "Light", "dark": "Dark"}
# light or dark underneath: what the 3D view's sketch colours, the
# selection colours and anything drawn on the chrome are tuned for
THEME_BASE = {"midnight": "dark", "copper": "dark", "charcoal": "dark",
              "olive": "dark", "slate": "dark", "light": "light",
              "dark": "dark"}
# Midnight Navy Light, made below with the other super light ones
DEFAULT_THEME = "midnight_light"

# The tones the toolbar icons are drawn in: an outline, an accent and a
# solid, a clear step apart so a 16 pixel icon does not turn to a smudge.
ICON_TONES = {
    "light": ("#2b3540", "#b9820f", "#7a8693"),
    "dark": ("#d5dee8", "#93a6bb", "#67737f"),
    "midnight": ("#d8e1f0", "#86a8e6", "#66758f"),
    "copper": ("#efe0d9", "#e2916f", "#7d6a62"),
    "charcoal": ("#d5dde3", "#a3b3bf", "#69737a"),
    "olive": ("#e4e8d6", "#b9c77b", "#6f765c"),
    "slate": ("#e8edf5", "#78bcf2", "#8995a9"),
}


def _mix(a: str, b: str, t: float) -> str:
    """Two "#rrggbb" colours mixed, t of the way from a to b."""
    pa = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(
        int(round(x + (y - x) * t)) for x, y in zip(pa, pb))


def _super_light(colour: str) -> Dict[str, Any]:
    """A scheme nearly white, only a tone of the colour in it: the chrome
    and the backdrop barely tinted, the colour itself for what is picked."""
    white, ink = "#ffffff", "#0b0d10"
    return dict(LIGHT, **{
        "window": _mix(white, colour, 0.06),
        "ribbon": _mix(white, colour, 0.025),
        "ribbon_tab": _mix(white, colour, 0.10),
        "ribbon_tab_active": _mix(white, colour, 0.025),
        "panel": _mix(white, colour, 0.04),
        "panel_alt": _mix(white, colour, 0.12),
        "border": _mix(white, colour, 0.22),
        "border_light": _mix(white, colour, 0.34),
        "text": _mix(ink, colour, 0.22),
        "text_dim": _mix(_mix(ink, colour, 0.45), white, 0.25),
        "text_disabled": _mix(white, colour, 0.40),
        "field_disabled": _mix(white, colour, 0.08),
        "button_disabled": _mix(white, colour, 0.07),
        "tree_hidden": _mix(white, colour, 0.45),
        "tree_faint": _mix(white, colour, 0.52),
        "accent": colour,
        "accent_dark": _mix(colour, ink, 0.18),
        "accent_soft": _mix(white, colour, 0.18),
        "on_accent": "#ffffff",
        "wordmark": _mix(ink, colour, 0.5),
        "cube_box": _mix(white, colour, 0.08),
        "bg_top": _linear(_mix(white, colour, 0.02)),
        "bg_bottom": _linear(_mix(white, colour, 0.24)),
        "paper_selected": _mix(white, colour, 0.6),
    })


# The super light one of each: the same colours, nearly white; Slate Blue's
# is replaced below by one of its own, and gives this its icons' colour
for _key, _colour, _name in (("midnight", "#263a64", "Midnight Navy"),
                             ("copper", "#a8563c", "Copper Rust"),
                             ("charcoal", "#424a50", "Charcoal"),
                             ("olive", "#6c773e", "Olive Moss"),
                             ("slate", "#0a6ebd", "Slate Blue")):
    _light_key = _key + "_light"
    THEMES[_light_key] = _super_light(_colour)
    THEME_NAMES[_light_key] = _name + " Light"
    THEME_BASE[_light_key] = "light"
    ICON_TONES[_light_key] = (_mix("#0b0d10", _colour, 0.30), _colour,
                              _mix(_mix("#0b0d10", _colour, 0.5), "#ffffff",
                                   0.35))

# What is picked in the view, and what the pointer is over, in each
# scheme's own colour, light and dark alike: a picked face was orange in
# every scheme, and read as paint (the plain Light and Dark keep theirs)
SELECTION = {
    "midnight": ("#2f7cf6", "#7cc8ff"),     # bright blue, light cyan
    "copper": ("#e2703a", "#f5b48d"),       # copper, light copper
    "charcoal": ("#4f8ec4", "#a3c8e6"),     # steel, light steel
    "olive": ("#8bb021", "#cbe07c"),        # moss, light moss
    "slate": ("#3d9be9", "#9ad2fb"),        # sky blue, light sky
}
for _key, (_picked, _hover) in SELECTION.items():
    for _scheme in (_key, _key + "_light"):
        if _scheme in THEMES:
            THEMES[_scheme] = dict(THEMES[_scheme],
                                   highlight=_linear(_picked),
                                   preselect=_linear(_hover))

# Slate Blue Light is the light chrome Inventor users come from, as Slate
# Blue is the dark one: grey round a near white ribbon with a blue line, the
# tab in front filled in blue, File alone in orange, and a blue sky behind
# the part.  That sky is darker than the other light ones' backdrop, so what
# is drawn faint in a sketch is drawn darker on it.
THEMES["slate_light"].update({
    "window": "#ececec",
    "ribbon": "#f7f7f7",
    "ribbon_tab": "#dcdcdc",
    "ribbon_tab_active": "#f7f7f7",
    "tab_fill": "#0a78c8",
    "on_tab_fill": "#ffffff",
    "ribbon_line": "#0a78c8",
    "file_button": "#f39a14",
    "file_hover": "#ffb13d",
    "on_file": "#20160a",
    "panel": "#f7f7f7",
    "panel_alt": "#e3e8ee",
    "border": "#cdd1d6",
    "border_light": "#aab2bb",
    "text": "#23272c",
    "text_dim": "#565e67",
    "text_disabled": "#a0a5ab",
    "accent": "#0a6ebd",
    "accent_dark": "#085a9c",
    "accent_soft": "#c6dcf3",
    "wordmark": "#23272c",
    "bg_top": _linear("#a9b9cf"),
    "bg_bottom": _linear("#d6e4f4"),
    "sketch_free": _screen("#4b33bd"),
    "sketch_construction": _screen("#4d5966"),
    "sketch_projected": _screen("#805a00"),
    "sketch_ground": _screen("#116b34"),
    "sketch_dim": _screen("#0c5a3c"),
    "sketch_preview": _screen("#4d5966"),
    "sketch_reference": _screen("#566270"),
    "sketch_reference_dim": _screen("#46515d"),
    "annotation": _screen("#7d4c00"),
})

# which beaver goes on the window and the taskbar: the tile in the
# scheme's own colour, from inventcraft/ui/brand/<folder> ("" is the navy one)
THEME_BRAND = {"midnight": "", "copper": "copper", "charcoal": "charcoal",
               "olive": "olive", "slate": "charcoal", "light": "",
               "dark": "charcoal"}
for _key in list(THEME_BRAND):
    if _key + "_light" in THEMES:
        THEME_BRAND[_key + "_light"] = THEME_BRAND[_key]


def brand_folder_name() -> str:
    """The brand folder of the scheme in use."""
    return THEME_BRAND.get(_current, "")


_current = "light"


class C:
    """Named colours - one place to retune the whole application.

    Filled from the scheme in use; ``set_theme`` swaps them all at once.
    """


for _name, _value in LIGHT.items():
    setattr(C, _name, _value)


SYSTEM_SUFFIX = "_system"
for _key, _name in (("midnight", "Midnight Navy"), ("copper", "Copper Rust"),
                    ("charcoal", "Charcoal"), ("olive", "Olive Moss"),
                    ("slate", "Slate Blue")):
    THEME_NAMES[_key + SYSTEM_SUFFIX] = _name + ", following the system"


def system_is_dark() -> bool:
    """Whether the operating system is set to a dark look right now."""
    try:
        app = QtGui.QGuiApplication.instance()
        if app is not None:
            scheme = app.styleHints().colorScheme()
            if scheme == QtCore.Qt.ColorScheme.Dark:
                return True
            if scheme == QtCore.Qt.ColorScheme.Light:
                return False
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Themes"
                    r"\Personalize") as key:
                return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
        except OSError:
            return False
    return False


def resolve(name: str) -> str:
    """The scheme a preference means now: a "_system" one is the light or
    the dark version of its colour, as the system is set (FreeCAD #29297)."""
    if name.endswith(SYSTEM_SUFFIX):
        colour = name[:-len(SYSTEM_SUFFIX)]
        return colour if system_is_dark() else colour + "_light"
    return name


def current_theme() -> str:
    return _current


def is_dark() -> bool:
    """Whether the scheme in use is a dark one underneath."""
    return THEME_BASE.get(_current) == "dark"


def set_theme(name: str) -> None:
    """Use a colour scheme: every named colour taken from it."""
    global _current
    name = resolve(name)
    _current = name if name in THEMES else DEFAULT_THEME
    for key, value in THEMES[_current].items():
        setattr(C, key, value)


FONT_STACK = '"Segoe UI", "Inter", system-ui, sans-serif'
MONO_STACK = '"Cascadia Mono", "Consolas", monospace'


def view_font(heavier: bool = False) -> str:
    """The window's font by its one name, for OpenCASCADE: it takes no list
    to choose from, and lettering given none comes out in a serif.
    ``heavier`` is its semibold, where there is one."""
    there = set(QtGui.QFontDatabase.families())
    for name in re.findall(r'"([^"]+)"', FONT_STACK):
        if name in there:
            semibold = name + " Semibold"
            return semibold if heavier and semibold in there else name
    return QtGui.QFontInfo(QtGui.QFont()).family()

# The wordmark wants a heavy grotesque with flat sides, not the interface
# font at a heavier weight - Segoe UI has no black cut, so it falls back to
# whichever of these is installed before settling for bolding the UI face.
WORDMARK_STACK = ('"Archivo Black", "Inter", "Segoe UI Variable Display",'
                  ' "Segoe UI Semibold", "Arial Black", sans-serif')


def qcolor(hex_or_tuple) -> QtGui.QColor:
    if isinstance(hex_or_tuple, str):
        return QtGui.QColor(hex_or_tuple)
    r, g, b = hex_or_tuple
    return QtGui.QColor(int(r * 255), int(g * 255), int(b * 255))


STYLESHEET = """
* {{
    font-family: {font};
    font-size: 12px;
}}

QWidget {{
    background: {window};
    color: {text};
}}

/* Wide enough to take hold of: a 1 px separator had the resize cursor on
   one pixel, and a click beside it took the dock's title bar and moved
   the whole panel.  Drawn as the window with a hairline down its middle. */
QMainWindow::separator {{
    background: {window};
    width: 9px;
    height: 9px;
}}
QMainWindow::separator:horizontal {{
    border-left: 4px solid {window};
    border-right: 4px solid {window};
    background: {border};
}}
QMainWindow::separator:vertical {{
    border-top: 4px solid {window};
    border-bottom: 4px solid {window};
    background: {border};
}}
QMainWindow::separator:hover {{
    background: {accent};
}}

/* ---------------------------------------------------------------- ribbon */

#RibbonBar {{
    background: {ribbon};
    border-bottom: 1px solid {ribbon_line};
}}

QToolButton#WindowButton, QToolButton#WindowClose {{
    border: none;
    border-radius: 0px;
    background: transparent;
}}
QToolButton#WindowButton:hover {{
    background: {hover_overlay};
}}
QToolButton#WindowClose:hover {{
    background: #c42b1c;
}}

/* what the tabs' pages lie in was painted as the window, over the ribbon's
   own colour: next to nothing in most schemes, all of it in Slate Blue */
#RibbonBar QStackedWidget, RibbonTab {{
    background: {ribbon};
}}
#RibbonBar QStackedWidget {{
    border-bottom: {ribbon_under};
}}
RibbonPanel .QWidget, RibbonPanel QLabel, #RibbonTabStrip QLabel {{
    background: transparent;
}}

#RibbonQat {{
    background: {window};
    border-bottom: 1px solid {border};
}}

#RibbonTitle {{
    background: {window};
}}

#RibbonTabStrip {{
    background: {ribbon_tab};
    border-bottom: 1px solid {ribbon_line};
}}

#RibbonTabButton {{
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 6px 16px 5px 16px;
    color: {text_dim};
    font-size: 12px;
}}
#RibbonTabStrip[close="true"] #RibbonTabButton {{
    padding: 6px 7px 5px 7px;
}}
#RibbonTabButton:hover {{
    color: {text};
    background: {panel_alt};
}}
#RibbonTabButton:checked {{
    color: {on_tab_fill};
    background: {tab_fill};
    border-bottom: 2px solid {tab_line};
    font-weight: 600;
}}

#RibbonPanel {{
    background: transparent;
    border-right: 1px solid {divide};
}}

#QuickButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 3px;
}}
#QuickButton:hover {{
    background: {panel_alt};
    border: 1px solid {border_light};
}}
#QuickButton:pressed {{
    background: {accent_soft};
}}
#QuickButton:checked {{
    background: {accent_soft};
    border: 1px solid {accent};
}}

#RibbonPanelTitle {{
    color: {text_dim};
    font-size: 10px;
    padding-top: 1px;
}}

#RibbonButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 3px;
    padding: 4px 4px;
    color: {text};
    text-align: center;
}}
#RibbonButton:hover {{
    background: {panel_alt};
    border: 1px solid {border_light};
}}
#RibbonButton:pressed, #RibbonButton:checked {{
    background: {accent_soft};
    border: 1px solid {accent};
}}
#RibbonButton:disabled {{
    color: {text_disabled};
}}

#RibbonSmallButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 3px;
    padding: 2px 5px 2px 3px;
    color: {text};
    text-align: left;
}}
#RibbonSmallButton:hover {{
    background: {panel_alt};
    border: 1px solid {border_light};
}}
#RibbonSmallButton:pressed, #RibbonSmallButton:checked {{
    background: {accent_soft};
    border: 1px solid {accent};
}}
#RibbonSmallButton:disabled {{
    color: {text_disabled};
}}

/* ----------------------------------------------------------- dock panels */

QDockWidget {{
    color: {text_dim};
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
}}
QDockWidget::title {{
    background: {panel_alt};
    padding: 5px 8px;
    border-bottom: 1px solid {border};
    font-size: 11px;
    font-weight: 600;
    color: {text};
}}

QTreeWidget, QTreeView, QListWidget, QListView, QTableWidget {{
    background: {panel};
    alternate-background-color: {panel_alt};
    border: none;
    outline: none;
    selection-background-color: {accent_soft};
}}
QTreeWidget::item, QListWidget::item, QListView::item {{
    padding: 3px 2px;
    border: none;
}}
QTreeWidget::item:hover, QListWidget::item:hover, QListView::item:hover {{
    background: {panel_alt};
}}
QTreeWidget::item:selected, QListWidget::item:selected, QListView::item:selected {{
    background: {accent_soft};
    color: {text_bright};
}}
QHeaderView::section {{
    background: {panel_alt};
    color: {text_dim};
    padding: 4px 6px;
    border: none;
    border-right: 1px solid {border};
    border-bottom: 1px solid {border};
}}
QTableWidget {{
    gridline-color: {border};
}}
QTableWidget::item:selected {{
    background: {accent_soft};
}}

/* --------------------------------------------------------------- inputs */

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {ribbon_tab};
    border: 1px solid {border};
    border-radius: 3px;
    padding: 4px 6px;
    color: {text};
    selection-background-color: {accent};
    /* the accent is light now, so highlighted text has to go dark */
    selection-color: {on_accent};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus,
QPlainTextEdit:focus {{
    border: 1px solid {accent};
}}
QLineEdit[invalid="true"] {{
    border: 1px solid {error};
}}
QLineEdit:disabled, QComboBox:disabled {{
    color: {text_disabled};
    background: {field_disabled};
}}

QComboBox::drop-down {{
    border: none;
    width: 18px;
}}
QComboBox::down-arrow, QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{icons}/drop_arrow.svg");
    width: 11px;
    height: 11px;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{icons}/rise_arrow.svg");
    width: 11px;
    height: 11px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    border: none;
    background: transparent;
    width: 16px;
}}
QComboBox QAbstractItemView {{
    background: {panel_alt};
    border: 1px solid {border_light};
    selection-background-color: {accent_soft};
    outline: none;
}}

QPushButton {{
    background: {panel_alt};
    border: 1px solid {border_light};
    border-radius: 3px;
    padding: 5px 14px;
    color: {text};
    min-width: 68px;
}}
QPushButton:hover {{
    background: {border};
    border-color: {accent};
}}
QPushButton:pressed {{
    background: {accent_soft};
}}
QPushButton:disabled {{
    color: {text_disabled};
    background: {button_disabled};
}}
QPushButton[primary="true"] {{
    background: {accent_dark};
    border-color: {accent};
    color: {on_accent};
    font-weight: 600;
}}
QPushButton[primary="true"]:hover {{
    background: {accent};
}}
/* what cannot be pressed yet does not look as if it could */
QPushButton[primary="true"]:disabled {{
    color: {text_disabled};
    background: {button_disabled};
    border-color: {border};
}}
QPushButton[slim="true"] {{
    min-width: 0;
    padding: 5px 7px;
}}

#PanelTitle {{
    font-size: 13px;
    font-weight: 600;
}}
#PanelHelp {{
    border: 1px solid {border_light};
    border-radius: 10px;
    color: {text_dim};
}}

/* a panel's groups, their headings and the fields that pick */
#SectionBand {{
    background: transparent;
    border: none;
    border-top: 1px solid {border};
    border-radius: 0;
    color: {text};
    font-weight: 600;
    text-align: left;
    padding: 4px 2px 2px 0;
}}
#SectionBand:hover {{
    color: {accent};
}}
/* Measure's results */
#MeasureRow:hover {{
    background: {ribbon_tab};
}}
#MeasureRow[main="true"] {{
    background: {accent_soft};
}}
#MeasureRow QLabel {{
    background: transparent;
}}
#MeasureSign {{
    background: transparent;
    border: none;
    font-size: 16px;
    font-weight: 700;
    padding: 0;
}}
#MeasureSign:hover {{
    background: {accent_soft};
}}
#PickField {{
    background: {ribbon_tab};
    border: 1px solid {border};
    border-left: 3px solid {border_light};
    border-radius: 4px;
    text-align: left;
    padding: 3px 6px;
    min-width: 0;
}}
#PickField:hover {{
    border-color: {accent};
}}
#PickField:checked {{
    background: {accent_soft};
    border-color: {accent};
    border-left: 3px solid {accent};
}}
#PickField:disabled {{
    color: {text_disabled};
}}

/* one of a few, in words, side by side */
#ChoiceButton {{
    background: {panel_alt};
    border: 1px solid {border_light};
    border-radius: 0;
    margin-left: -1px;
    padding: 4px 8px;
    min-width: 0;
}}
#ChoiceButton:hover {{
    border-color: {accent};
}}
#ChoiceButton:checked {{
    background: {accent_soft};
    border-color: {accent};
    font-weight: 600;
}}
#ChoiceButton:disabled {{
    color: {text_disabled};
}}

/* how it will read, over the pages that change it */
#Preview {{
    background: {panel_alt};
    border: 1px solid {border};
    border-radius: 4px;
    font-size: 21px;
    padding: 8px;
}}

/* one value that is what the window is about */
#BigValue {{
    font-size: 19px;
    font-weight: 600;
    padding: 4px;
}}

/* what will be made, in one line over the buttons */
#Summary {{
    color: {ok};
    border-top: 1px solid {border};
    padding: 7px 2px 1px 2px;
}}

/* the arrows and choices of a dialog, framed as buttons are */
#FormButton {{
    background: {panel_alt};
    border: 1px solid {border_light};
    border-radius: 3px;
}}
#FormButton:hover {{
    border-color: {accent};
}}
#FormButton:checked {{
    background: {accent_soft};
    border-color: {accent};
}}
#FormButton:disabled {{
    background: transparent;
    border-color: {border};
    color: {text_disabled};
}}

QCheckBox, QRadioButton {{
    spacing: 6px;
    padding: 2px 0;
}}
QCheckBox::indicator, QRadioButton::indicator, QListView::indicator,
QTreeView::indicator {{
    width: 13px;
    height: 13px;
    border: 1px solid {border_light};
    background: {ribbon_tab};
    border-radius: 2px;
}}
QRadioButton::indicator {{
    border-radius: 7px;
}}
QCheckBox::indicator:enabled, QRadioButton::indicator:enabled,
QListView::indicator:enabled, QTreeView::indicator:enabled {{
    border-color: {text_dim};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked,
QListView::indicator:checked, QTreeView::indicator:checked {{
    background: {accent};
    border-color: {accent};
}}
QCheckBox::indicator:checked, QListView::indicator:checked,
QTreeView::indicator:checked {{
    image: url("{icons}/tick.svg");
}}

QGroupBox {{
    border: 1px solid {border};
    border-radius: 3px;
    margin-top: 9px;
    padding-top: 8px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: {text_dim};
    font-size: 11px;
}}

/* Cancel, then what does it, at the right of every window */
QDialogButtonBox {{
    button-layout: 3;
}}

/* the groups of a window: a name over its rows, no frame */
QGroupBox#FlatGroup {{
    border: none;
    border-top: 1px solid {border};
    border-radius: 0;
    margin-top: 6px;
    padding-top: 16px;
}}
QGroupBox#FlatGroup::title {{
    subcontrol-origin: padding;
    left: 0;
    top: 3px;
    padding: 0;
    color: {text};
    font-size: 12px;
    font-weight: 600;
}}

QLabel[hint="true"] {{
    color: {text_dim};
    font-size: 11px;
}}
QLabel[error="true"] {{
    color: {error};
}}

/* -------------------------------------------------------------- various */

QToolTip {{
    background: {panel_alt};
    color: {text};
    border: 1px solid {border_light};
    padding: 4px 6px;
}}

QStatusBar {{
    background: {status_bar};
    border-top: 1px solid {divide};
    color: {text_dim};
}}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel, QStatusBar .QWidget, QStatusBar QToolButton,
QStatusBar QSizeGrip {{ background: transparent; }}

QScrollBar:vertical {{
    background: transparent;
    width: 11px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {border_light};
    border-radius: 5px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: {accent}; }}
QScrollBar:horizontal {{
    background: transparent;
    height: 11px;
}}
QScrollBar::handle:horizontal {{
    background: {border_light};
    border-radius: 5px;
    min-width: 24px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QMenu {{
    background: {panel_alt};
    border: 1px solid {border_light};
    padding: 4px;
}}
QMenu::item {{
    padding: 5px 24px 5px 10px;
    border-radius: 2px;
}}
QMenu::item:selected {{ background: {accent_soft}; }}
/* a menu entry that cannot be used says so (GitHub #47) */
QMenu::item:disabled {{ color: {text_dim}; }}
QMenu::separator {{
    height: 1px;
    background: {border};
    margin: 4px 6px;
}}

QSplitter::handle {{ background: {border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}

QProgressBar {{
    border: 1px solid {border};
    border-radius: 2px;
    background: {ribbon_tab};
    text-align: center;
    height: 6px;
}}
QProgressBar::chunk {{ background: {accent}; }}
"""


def stylesheet() -> str:
    return browser_mode_css() + STYLESHEET.format(
        font=FONT_STACK,
        icons=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "assets", "icons").replace(os.sep, "/"),
        window=C.window,
        ribbon=C.ribbon,
        ribbon_tab=C.ribbon_tab,
        ribbon_line=C.ribbon_line or C.border,
        ribbon_under="1px solid " + (C.ribbon_line or C.divide or C.border),
        divide=C.divide or C.border,
        status_bar=C.status_bar or C.ribbon_tab,
        tab_fill=C.tab_fill or C.ribbon,
        on_tab_fill=C.on_tab_fill or C.text_bright,
        tab_line=C.tab_fill or C.accent,
        panel=C.panel,
        panel_alt=C.panel_alt,
        border=C.border,
        border_light=C.border_light,
        text=C.text,
        text_dim=C.text_dim,
        text_bright=C.text_bright,
        accent=C.accent,
        accent_dark=C.accent_dark,
        accent_soft=C.accent_soft,
        on_accent=C.on_accent,
        error=C.error,
        text_disabled=C.text_disabled,
        field_disabled=C.field_disabled,
        button_disabled=C.button_disabled,
        hover_overlay=C.hover_overlay,
        ok=C.ok,
    )


def browser_mode_css() -> str:
    return BROWSER_MODE_CSS % {
        "panel": C.panel, "border": C.border, "dim": C.text_dim,
        "text": C.text, "accent": C.accent, "line": C.border_light}


BROWSER_MODE_CSS = """
#BrowserModeBar { background: %(panel)s;
                  border-bottom: 1px solid %(border)s; }
#BrowserModeLine { background: %(line)s; border: none; }
#BrowserModeTab { color: %(dim)s; background: transparent; border: none;
                  border-bottom: 2px solid transparent;
                  padding: 3px 10px 4px 10px; font-size: 11px; }
#BrowserModeTab:hover { color: %(text)s; }
#BrowserModeTab:checked { color: %(text)s;
                          border-bottom: 2px solid %(accent)s; }
"""


# --------------------------------------------------------------- overrides
#
# The palette above is what InventCraft ships with.  A user may repaint a few of
# it from Preferences - the viewport background and the sketch line
# colours - and those are theirs, not the document's, so they live in the
# preferences file and are laid over the palette at startup.

def shipped(key: str) -> Any:
    """The colour the scheme in use came with, whatever it is set to now."""
    return THEMES[_current].get(key)


def as_hex(value: Any) -> str:
    """A palette entry as "#rrggbb", whether it is stored that way or not.

    The viewport wants its background as floats and everything else wants
    a string, which is an implementation detail no colour picker should
    have to know about.
    """
    if isinstance(value, tuple):
        return "#%02x%02x%02x" % tuple(
            max(0, min(255, int(round(c * 255.0)))) for c in value[:3])
    return str(value)


def _as_stored(key: str, text: str) -> Any:
    if isinstance(shipped(key), tuple):
        text = text.lstrip("#")
        return tuple(int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return text


def apply_colours(mapping: Optional[Dict[str, str]] = None) -> None:
    """Lay the user's colours over the palette, or take them off again."""
    chosen = (user_prefs.prefs().colours_for(_current) if mapping is None
              else mapping)
    for key, shipped_value in THEMES[_current].items():
        text = chosen.get(key)
        try:
            setattr(C, key, _as_stored(key, text) if text else shipped_value)
        except (ValueError, IndexError):
            setattr(C, key, shipped_value)
