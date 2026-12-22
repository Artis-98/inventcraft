"""Workspaces: which ribbon tabs and panels show, by trade.

A cabinet maker never opens Pipe Bends and a machinist never opens Snap Fit.
A workspace leaves out what its trade does not use.  Nothing is taken from
the program: Search commands still finds and runs every command, a file
made with one opens and edits in any, and what a workspace shows can be
changed tab by tab and panel by panel.

A place is a tab's key, "Frame", or a panel in it, "Frame/Pipe".
"""
from __future__ import annotations

from typing import Dict, List, Tuple

GENERAL = "General"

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

# never left out: without these there is no way to work, or back
KEPT = ("3D Model", "Assemble", "Place Views", "CAM", "View", "Sketch",
        "Studio", "Flat Pattern", "Assemble/Return", "3D Model/Return")


def names() -> List[str]:
    return list(WORKSPACES)


def describe(name: str) -> str:
    return WORKSPACES.get(name, WORKSPACES[GENERAL])[0]


def shows(name: str, place: str,
          changed: Dict[str, Dict[str, bool]] = None) -> bool:
    """Whether a workspace shows a tab or a panel, somebody's own changes
    to it first."""
    if place in KEPT:
        return True
    own = (changed or {}).get(name or GENERAL, {})
    if place in own:
        return bool(own[place])
    return place not in WORKSPACES.get(name, WORKSPACES[GENERAL])[1]


def change(changed: Dict[str, Dict[str, bool]], name: str, place: str,
           on: bool) -> None:
    """Show or hide one place in a workspace; back to how it comes is no
    change at all."""
    name = name if name in WORKSPACES else GENERAL
    own = changed.setdefault(name, {})
    if on == (place not in WORKSPACES[name][1]):
        own.pop(place, None)
    else:
        own[place] = bool(on)
    if not own:
        changed.pop(name, None)
