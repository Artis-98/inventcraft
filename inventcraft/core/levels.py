"""Simple, Advanced and Expert: how much of InventCraft shows.

A workspace says which trade, a level says how deep.  Simple is for
somebody new to it, a child or a parent: the sketch, a dozen features, a
drawing with its sizes.  Advanced leaves out what only a specialist opens.
Expert is everything, and what InventCraft starts as.

A level only hides.  A file opens and edits the same at any of them, Search
commands still finds every command, and a tab or panel ticked by hand under
Show Panels or Show Tabs shows whatever the level says.

Simple names what it shows, so a tool added later does not turn up in it by
itself; Advanced names what it leaves out.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

SIMPLE = "Simple"
ADVANCED = "Advanced"
EXPERT = "Expert"
LEVELS: Dict[str, str] = {
    SIMPLE: "The basics only: sketch it, make it solid, put parts together, "
            "print it. Good for a first time, and for kids",
    ADVANCED: "Everything but what only a specialist opens",
    EXPERT: "Every tool",
}

ALL = None                              # every button of the panel
Buttons = Optional[Tuple[str, ...]]

# tab -> panel -> its buttons that show.  A tab not named here is not
# Simple's business: it comes with the kind of file (sheet metal, a cutting
# sheet, the Studio, Simulation) or with a plugin somebody put in themselves.
SHOWS: Dict[str, Dict[str, Buttons]] = {
    "3D Model": {
        "Sketch": ALL,
        "Create": ("Extrude", "Revolve", "Import"),
        "Primitives": ALL,
        "Modify": ("Hole", "Fillet", "Chamfer", "Shell", "Move Body"),
        "Pattern": ALL,
        "Return": ALL,
    },
    "Sketch": {
        "Create": ("Line", "Rectangle Two Point", "Circle Center Point",
                 "Arc Center Point", "Text", "Fillet"),
        "Modify": ("Trim", "Offset"),
        "Pattern": ("Mirror",),
        "Constrain": ("Dimension", "Horizontal", "Vertical", "Equal"),
        "Insert": ("Insert Image",),
        "Format": ("Delete",),
        "Exit": ALL,
    },
    "Assemble": {
        "Component": ALL,
        "Position": ALL,
        "Relationships": ("Assemble", "Constrain"),
        "Return": ALL,
    },
    "Place Views": {
        "Create": ("Base", "Projected"),
        "Sheets": ("New Sheet",),
    },
    "Annotate": {
        "Dimension": ("Dimension", "Auto Dimension"),
        "Text": ("Text",),
        "Table": ("Parts List", "Auto Balloon"),
    },
    "Tools": {
        "Output": ("Export PDF", "Print..."),
    },
    "Manage Drawing": {
        "Update": ALL,
    },
    "Inspect": {
        "Measure": ("Measure",),
    },
    "Manage": {
        "Parameters": ("Parameters", "Customize"),
        "Update": ("Undo", "Redo", "Delete Feature"),
    },
    "Tools Model": {
        "Options": ("Application Options",),
    },
    "Manage Assembly": {
        "Manage": ("Bill of Materials", "Update All"),
    },
    "View": {
        "Navigate": ("Fit All", "Home", "Front", "Top", "Right"),
        "Appearance": ALL,
        "Workspace": ALL,
    },
    "Fabricate": {},
    "Assembly Model": {},
    "Explode": {},
    "Frame": {},
    "Design": {},
    "Annotate Model": {},
    "Environments": {},
    "Collaborate": {},
}
# the tabs that come with the kind of file or with a plugin: whole, always
OWN_KIND = ("Sheet Metal", "Flat Pattern", "CAM", "Studio", "Simulation",
            "Airflow",
            "Plugins",
            "3D Sketch")

# "tab/panel" -> the buttons Advanced leaves out
LEAVES_OUT: Dict[str, Buttons] = {
    "3D Model/Work Features": ("UCS",),
    "Assemble/Ports": ALL,
    "Assemble/Assembly Features": ("Cutout For", "Holes From", "Keep-outs"),
    "Assembly Model/Modify": ("Cutout For", "Holes From"),
    "Frame/End Treatments": ("Corners by Intent",),
    "Frame/Piping and Cables": ALL,
    "Frame/Analysis": ALL,
    "Place Views/Sheets": ("New Drawing State",),
    "Annotate/Symbols": ("Centerline Bisector", "GD&T Check"),
    "Manage Drawing/Styles and Standards": ALL,
    "Manage Drawing/Manage": ("icLogic",),
    "Inspect/Measure": ("Region Properties",),
    "Inspect/Analyze": ("Zebra", "Curvature"),
    "Inspect/Calculate": ALL,
    "Manage/Parameters": ("icLogic", "Code Feature"),
    "Manage/Machining": ALL,
    "Manage Assembly/Manage": ("icLogic",),
    "CAM/Sheet": ("icLogic",),
    "View/Visibility": ("Frame Time",),
}


def read(value: Any) -> str:
    return value if value in LEVELS else EXPERT


def shows(level: str, place: str) -> bool:
    """Whether a level shows a place: "tab", "tab/panel" or
    "tab/panel/button", in English."""
    level = read(level)
    if level == EXPERT:
        return True
    tab, _, rest = place.partition("/")
    panel, _, button = rest.partition("/")
    panels = SHOWS.get(tab)
    if level == ADVANCED or panels is None:
        where = "%s/%s" % (tab, panel)
        if not panel or where not in LEAVES_OUT:
            return True
        out = LEAVES_OUT[where]
        return out is not ALL and button not in out
    if panel == "User Commands":
        return True
    if not panel:
        return bool(panels)
    if panel not in panels:
        return False
    return not button or panels[panel] is ALL or button in panels[panel]
