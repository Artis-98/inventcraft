"""Workspaces: which ribbon tabs and panels show, by trade.

A cabinet maker never opens Pipe Bends and a machinist never opens Snap Fit.
A workspace leaves out what its trade does not use.  Nothing is taken from
the program: Search commands still finds and runs every command, a file
made with one opens and edits in any, and what a workspace shows can be
changed tab by tab and panel by panel.

Somebody can make workspaces of their own, and put any command on any tab,
in its User Commands panel.

A place is a tab's key, "Frame", or a panel in it, "Frame/Pipe".
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from . import levels

GENERAL = "General"
# what shows until somebody picks
DEFAULT = "Metal Fabrication"
USER_PANEL = "User Commands"

# name -> (what it is for, what it leaves out)
WORKSPACES: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    GENERAL: ("Every tab and panel", ()),
    "Metal Fabrication": (
        "Sheet metal, frames, pipes and plate",
        ("Fabricate/Prepare", "Fabricate/Shape",
         "Fabricate/Clips and Hinges")),
    "Woodwork": (
        "Panels, joints and cut lists",
        ("3D Model/Convert", "Fabricate/Prepare",
         "Fabricate/Clips and Hinges", "Frame/Pipe",
         "Frame/Piping and Cables", "Frame/Analysis")),
    "3D Printing": (
        "Printed parts and their fits",
        ("3D Model/Convert", "Frame", "Manage/Machining")),
    "Machining": (
        "Turned and milled parts",
        ("Fabricate", "Frame", "3D Model/Convert")),
}
ICONS = {GENERAL: "box", "Metal Fabrication": "frame_corner",
         "Woodwork": "finger_joint", "3D Printing": "print_check",
         "Machining": "milling_3d"}
# to choose from for one of your own
OWN_ICONS = ("feature", "sm_flange", "frame_member", "pipe_bends", "gusset",
             "welds", "dovetail", "tab_slot", "shaft", "spur_gears",
             "bearing", "spring_gen", "bolted", "heat_set_insert", "knurl",
             "thread", "sphere", "loft", "sweep", "shell", "stack",
             "spacemouse", "render", "tip_over")

# never left out: without these there is no way to work, or back
KEPT = ("3D Model", "Assemble", "Place Views", "CAM", "View", "Sketch",
        "Studio", "Flat Pattern", "Fabricate/Workspace",
        "View/Workspace")


def kept(place: str) -> bool:
    """One of those, or the Return of any tab."""
    return place in KEPT or place.split("/")[1:2] == ["Return"]


# somebody's own: name -> {"icon": name, "hides": [places]}
Own = Dict[str, Dict[str, Any]]


def names(own: Own = None) -> List[str]:
    return list(WORKSPACES) + [n for n in own or {} if n not in WORKSPACES]


def current(name: str, own: Own = None) -> str:
    """The workspace shown for what is kept in the preferences: the
    default for nothing yet, or for one deleted since."""
    return name if name in WORKSPACES or name in (own or {}) else DEFAULT


def describe(name: str, own: Own = None) -> str:
    if name in WORKSPACES:
        return WORKSPACES[name][0]
    return "Your own" if name in (own or {}) else WORKSPACES[DEFAULT][0]


def icon(name: str, own: Own = None) -> str:
    return ICONS.get(name) or str((own or {}).get(name, {}).get("icon")
                                  or OWN_ICONS[0])


def hides(name: str, own: Own = None) -> Tuple[str, ...]:
    """What a workspace leaves out as it comes."""
    if name in WORKSPACES:
        return WORKSPACES[name][1]
    if name in (own or {}):
        return tuple(own[name].get("hides") or ())
    return WORKSPACES[DEFAULT][1]


def shows(name: str, place: str,
          changed: Dict[str, Dict[str, bool]] = None,
          own: Own = None, level: str = levels.EXPERT) -> bool:
    """Whether a workspace, at a level, shows a tab, a panel or a button of
    one ("tab/panel/button"), somebody's own changes to it first."""
    if kept(place):
        return True
    name = current(name, own)
    mine = (changed or {}).get(name, {})
    if place in mine:
        return bool(mine[place])
    if place in hides(name, own):
        return False
    # what somebody ticked shows whole, whatever the level
    above = place.split("/")
    for n in range(1, len(above)):
        up = "/".join(above[:n])
        if mine.get(up) and not levels.shows(level, up):
            return True
    if len(above) == 3 and mine.get("/".join(above[:2])):
        return True
    return levels.shows(level, place)


def change(changed: Dict[str, Dict[str, bool]], name: str, place: str,
           on: bool, own: Own = None, level: str = levels.EXPERT) -> None:
    """Show or hide one place in a workspace; back to how it comes is no
    change at all."""
    name = current(name, own)
    mine = changed.setdefault(name, {})
    if on == (place not in hides(name, own) and levels.shows(level, place)):
        mine.pop(place, None)
    else:
        mine[place] = bool(on)
    if not mine:
        changed.pop(name, None)


def problem(name: str, own: Own = None) -> str:
    """Why a new workspace cannot have this name, or ""."""
    name = name.strip()
    if not name:
        return "Give it a name."
    if len(name) > 40:
        return "Use 40 letters or fewer."
    if name.lower() in (n.lower() for n in names(own)):
        return "There is a workspace called %s already." % name
    return ""


def make(mine, name: str, icon_name: str = "", like: str = "") -> str:
    """A workspace of somebody's own, starting as ``like`` is now: what it
    shows and its User Commands.  ``mine`` is the preferences."""
    name = name.strip()
    why = problem(name, mine.workspaces_own)
    if why:
        raise ValueError(why)
    like = current(like or mine.workspace, mine.workspaces_own)
    left = set(hides(like, mine.workspaces_own))
    for place, on in mine.workspace_changes.get(like, {}).items():
        (left.discard if on else left.add)(place)
    mine.workspaces_own[name] = {"icon": icon_name or OWN_ICONS[0],
                                 "hides": sorted(left)}
    if mine.workspace_commands.get(like):
        mine.workspace_commands[name] = {
            tab: [dict(c) for c in rows] for tab, rows in
            mine.workspace_commands[like].items()}
    return name


def rename(mine, old: str, new: str) -> str:
    new = new.strip()
    others = {n: v for n, v in mine.workspaces_own.items() if n != old}
    why = problem(new, others)
    if why:
        raise ValueError(why)
    mine.workspaces_own = {new if n == old else n: v
                           for n, v in mine.workspaces_own.items()}
    for held in (mine.workspace_changes, mine.workspace_commands):
        if old in held:
            held[new] = held.pop(old)
    if mine.workspace == old:
        mine.workspace = new
    return new


def remove(mine, name: str) -> None:
    mine.workspaces_own.pop(name, None)
    mine.workspace_changes.pop(name, None)
    mine.workspace_commands.pop(name, None)
    if mine.workspace == name:
        mine.workspace = GENERAL


def read_own(data: Any) -> Own:
    if not isinstance(data, dict):
        return {}
    return {str(n): {"icon": str(v.get("icon") or OWN_ICONS[0]),
                     "hides": [str(p) for p in v.get("hides") or ()]}
            for n, v in data.items()
            if isinstance(v, dict) and n not in WORKSPACES}


def read_commands(data: Any) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """{workspace: {tab: [{"command", "large", "text"}]}}"""
    out: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    for name, tabs in (data.items() if isinstance(data, dict) else ()):
        if not isinstance(tabs, dict):
            continue
        for tab, rows in tabs.items():
            good = [{"command": str(r["command"]),
                     "large": r.get("large") is not False,
                     "text": r.get("text") is not False}
                    for r in (rows if isinstance(rows, list) else ())
                    if isinstance(r, dict) and r.get("command")]
            if good:
                out.setdefault(str(name), {})[str(tab)] = good
    return out
