"""Where on InventCraft's own ribbon a plugin may put a button.

Each panel has an id, "sheet-metal/create", and each button on it one
under that, "sheet-metal/create/flange", for the list its arrow opens.
Plugins are written against these, so an id stays when a caption changes:
the new caption goes in here beside the old id, never instead of it.
tests/test_plugin_places.py holds the window to this list.
"""
from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

# id: (the tab's title, the panel's title, its buttons)
PANELS: Dict[str, Tuple[str, str, Tuple[str, ...]]] = {
    "sheet-metal/sketch": (
        "Sheet Metal", "Sketch", (
            "start-2d-sketch",)),
    "sheet-metal/create": (
        "Sheet Metal", "Create", (
            "face", "flange", "contour-flange", "hem", "fold",)),
    "sheet-metal/modify": (
        "Sheet Metal", "Modify", (
            "cut", "hole", "corner-round", "corner-seam", "punch",
            "tab-and-slot",)),
    "sheet-metal/work-features": (
        "Sheet Metal", "Work Features", (
            "plane", "axis", "point", "ucs",)),
    "sheet-metal/pattern": (
        "Sheet Metal", "Pattern", (
            "rectangular-pattern", "circular-pattern", "mirror",)),
    "sheet-metal/setup": (
        "Sheet Metal", "Setup", (
            "sheet-metal-defaults",)),
    "sheet-metal/convert": (
        "Sheet Metal", "Convert", (
            "convert-to-standard-part",)),
    "sheet-metal/manufacture": (
        "Sheet Metal", "Manufacture", (
            "check-sheet", "bend-table", "shop", "punch-library",)),
    "sheet-metal/flat-pattern": (
        "Sheet Metal", "Flat Pattern", (
            "flat-pattern",)),
    "flat-pattern/create": (
        "Flat Pattern", "Create", (
            "bend-perforation",)),
    "flat-pattern/manage": (
        "Flat Pattern", "Manage", (
            "sheet-metal-defaults",)),
    "flat-pattern/export": (
        "Flat Pattern", "Export", (
            "save-copy-as-dxf",)),
    "3d-model/sketch": (
        "3D Model", "Sketch", (
            "start-2d-sketch",)),
    "3d-model/create": (
        "3D Model", "Create", (
            "extrude", "revolve", "sweep", "loft", "coil", "emboss", "rib",
            "decal", "derive", "import", "shaft",)),
    "3d-model/primitives": (
        "3D Model", "Primitives", (
            "box", "cylinder", "sphere",)),
    "3d-model/modify": (
        "3D Model", "Modify", (
            "hole", "fillet", "chamfer", "shell", "draft", "thread",
            "combine", "core-cavity",
            "split", "direct", "press-pull", "move-body", "bend-part",
            "twist", "delete-body",)),
    "3d-model/surface": (
        "3D Model", "Surface", (
            "patch", "stitch", "thicken", "sculpt", "ruled-surface",
            "trim-surface", "extend-surface", "replace-face", "remove-face",
            "repair",)),
    "3d-model/work-features": (
        "3D Model", "Work Features", (
            "plane", "axis", "point", "ucs",)),
    "3d-model/pattern": (
        "3D Model", "Pattern", (
            "rectangular-pattern", "circular-pattern", "mirror",)),
    "3d-model/convert": (
        "3D Model", "Convert", (
            "convert-to-sheet-metal", "convert-mesh",)),
    "fabricate/prepare": (
        "Fabricate", "Prepare", (
            "print-check", "split-for-bed", "coupon", "teardrop",)),
    "fabricate/shape": (
        "Fabricate", "Shape", (
            "lightening", "face-pattern", "rib", "boss", "rest", "grill",
            "lip", "knurl",)),
    "fabricate/clips-and-hinges": (
        "Fabricate", "Clips and Hinges", (
            "snap-fit", "hinge", "twist-lock", "t-bolt-pocket",)),
    "fabricate/joints": (
        "Fabricate", "Joints", (
            "joint-between-bodies", "tab-and-slot", "dovetail",
            "finger-joint",)),
    "fabricate/output": (
        "Fabricate", "Output", (
            "body-colours", "export-all",)),
    "3d-sketch/draw": (
        "3D Sketch", "Draw", (
            "line", "helical-curve", "arc-three-point", "spline",
            "intersection-curve", "project-to-surface", "include-geometry",)),
    "sketch/create": (
        "Sketch", "Create", (
            "line", "circle-center-point", "arc-center-point",
            "rectangle-two-point", "fillet", "chamfer", "text", "point",
            "project-geometry",)),
    "sketch/modify": (
        "Sketch", "Modify", (
            "move", "copy", "rotate", "trim", "extend", "split", "scale",
            "stretch", "offset",)),
    "sketch/pattern": (
        "Sketch", "Pattern", (
            "rectangular", "circular", "mirror",)),
    "sketch/constrain": (
        "Sketch", "Constrain", (
            "dimension", "coincident", "parallel", "tangent", "collinear",
            "perpendicular", "midpoint", "concentric", "horizontal",
            "symmetric", "fix", "vertical", "equal", "point-on",
            "check-profile",)),
    "sketch/insert": (
        "Sketch", "Insert", (
            "insert-image", "import-dxf", "export-dxf",)),
    "sketch/format": (
        "Sketch", "Format", (
            "construction", "driven-dimension", "delete",)),
    "assemble/component": (
        "Assemble", "Component", (
            "place-component-p", "create", "delete", "open-part",)),
    "assemble/position": (
        "Assemble", "Position", (
            "free-move", "free-rotate", "move-to", "ground", "free-mode",)),
    "assemble/relationships": (
        "Assemble", "Relationships", (
            "assemble", "constrain", "joint", "flush", "insert", "angle",
            "tangent", "parallel", "motion", "show", "show-sick",
            "hide-all",)),
    "assemble/pattern": (
        "Assemble", "Pattern", (
            "pattern", "copy", "mirror", "stack",)),
    "assemble/manage": (
        "Assemble", "Manage", (
            "bill-of-materials", "parameters",)),
    "assemble/work-features": (
        "Assemble", "Work Features", (
            "plane", "axis", "point",)),
    "assemble/ports": (
        "Assemble", "Ports", (
            "by-port", "fit", "place-patterned",)),
    "assemble/motion": (
        "Assemble", "Motion", (
            "drive",)),
    "assemble/assembly-features": (
        "Assemble", "Assembly Features", (
            "hole", "combine", "cutout-for", "holes-from", "joint-between-parts",
            "keep-outs", "features",)),
    "assembly-model/sketch": (
        "Assembly Model", "Sketch", (
            "start-2d-sketch",)),
    "assembly-model/modify": (
        "Assembly Model", "Modify", (
            "extrude", "hole", "cutout-for", "holes-from",)),
    "assembly-model/work-features": (
        "Assembly Model", "Work Features", (
            "plane", "axis", "point",)),
    "explode/move-parts": (
        "Explode", "Move Parts", (
            "tweak", "auto-explode", "suggest-steps", "add-move", "moves",)),
    "explode/views": (
        "Explode", "Views", (
            "empty-view", "rename", "delete-view",)),
    "explode/output": (
        "Explode", "Output", (
            "make-manual",)),
    "frame/frame": (
        "Frame", "Frame", (
            "insert-frame", "change", "refresh",)),
    "frame/pipe": (
        "Frame", "Pipe", (
            "insert-pipe", "pipe-corners", "cut-list",)),
    "frame/end-treatments": (
        "Frame", "End Treatments", (
            "miter", "corner-joint", "trim-extend", "notch",
            "lengthen-shorten", "corners-by-intent", "end-plate",
            "remove-end-treatments",)),
    "frame/fabrication": (
        "Frame", "Fabrication", (
            "saw-cut-list", "base-plate", "gusset",)),
    "frame/weld": (
        "Frame", "Weld", (
            "fillet-weld", "weld-all-joints", "weld-bead-report",)),
    "frame/piping-and-cables": (
        "Frame", "Piping and Cables", (
            "pipe-bends", "line-number", "spool-drawing", "wire-lengths",)),
    "frame/profiles": (
        "Frame", "Profiles", (
            "profile-library",)),
    "design/fasten": (
        "Design", "Fasten", (
            "bolted-connection", "insert-fasteners", "bolt-to-slot",
            "heat-set-insert",)),
    "design/frame": (
        "Design", "Frame", (
            "insert-frame", "change", "miter", "notch", "corner-joint",
            "trim-extend", "lengthen-shorten",)),
    "design/power-transmission": (
        "Design", "Power Transmission", (
            "shaft", "spur-gears", "bearing", "pulley",)),
    "design/spring": (
        "Design", "Spring", (
            "compression",)),
    "cam/sheet": (
        "CAM", "Sheet", (
            "sheet-and-tool", "regenerate", "parameters", "iclogic",)),
    "cam/parts": (
        "CAM", "Parts", (
            "add-part", "cut-face", "open-part", "delete",)),
    "cam/layout": (
        "CAM", "Layout", (
            "auto-arrange", "move-parts", "rotate-90", "mirror", "move-to",)),
    "cam/toolpath": (
        "CAM", "Toolpath", (
            "export-dxf", "write-g-code", "simulate", "show-toolpath",
            "look-down",)),
    "place-views/create": (
        "Place Views", "Create", (
            "base", "projected", "auxiliary", "section", "detail",
            "overlay",)),
    "place-views/modify": (
        "Place Views", "Modify", (
            "break", "break-out", "crop", "remove-breaks",)),
    "place-views/sketch": (
        "Place Views", "Sketch", (
            "start-sketch",)),
    "place-views/sheets": (
        "Place Views", "Sheets", (
            "new-sheet", "sheet-setup", "suppress-sheet",
            "new-drawing-state", "duplicate", "delete-sheet",)),
    "annotate/dimension": (
        "Annotate", "Dimension", (
            "dimension", "baseline", "ordinate", "chain", "auto-dimension",)),
    "annotate/feature-notes": (
        "Annotate", "Feature Notes", (
            "hole-and-thread", "auto-welds",)),
    "annotate/text": (
        "Annotate", "Text", (
            "text", "leader-text",)),
    "annotate/symbols": (
        "Annotate", "Symbols", (
            "centerline", "center-mark", "automated-centerlines",
            "centerline-bisector", "surface", "feature-control-frame",
            "datum-identifier", "weld-symbol", "gd-t-check",)),
    "annotate/retrieve": (
        "Annotate", "Retrieve", (
            "retrieve",)),
    "annotate/sketch": (
        "Annotate", "Sketch", (
            "start-sketch", "insert-image", "my-symbols",)),
    "annotate/table": (
        "Annotate", "Table", (
            "parts-list", "table", "hole-table", "bend-table", "balloon",
            "auto-balloon", "arrange-balloons",)),
    "annotate/revision": (
        "Annotate", "Revision", (
            "revision",)),
    "tools/check": (
        "Tools", "Check", (
            "check-layout",)),
    "tools/options": (
        "Tools", "Options", (
            "application-options", "document-settings",)),
    "tools/output": (
        "Tools", "Output", (
            "export-pdf", "dxf", "svg", "print",)),
    "manage-drawing/update": (
        "Manage Drawing", "Update", (
            "update",)),
    "manage-drawing/styles-and-standards": (
        "Manage Drawing", "Styles and Standards", (
            "styles-editor",)),
    "manage-drawing/manage": (
        "Manage Drawing", "Manage", (
            "icproperties", "iclogic",)),
    "annotate-model/dimension": (
        "Annotate Model", "Dimension", (
            "dimension",)),
    "annotate-model/feature-notes": (
        "Annotate Model", "Feature Notes", (
            "hole-thread-note",)),
    "annotate-model/geometric-annotations": (
        "Annotate Model", "Geometric Annotations", (
            "feature-control-frame", "datum-identifier", "gd-t-check",)),
    "annotate-model/visibility": (
        "Annotate Model", "Visibility", (
            "show-hide",)),
    "collaborate/comments": (
        "Collaborate", "Comments", (
            "comment", "comments", "show-hide",)),
    "collaborate/share": (
        "Collaborate", "Share", (
            "project-page", "publish",)),
    "inspect/measure": (
        "Inspect", "Measure", (
            "measure", "icproperties", "update-mass", "contents",
            "region-properties",)),
    "inspect/analyze": (
        "Inspect", "Analyze", (
            "zebra", "draft", "curvature", "wall-thickness", "compare",)),
    "inspect/check": (
        "Inspect", "Check", (
            "check-all-at-once",)),
    "inspect/manufacture": (
        "Inspect", "Manufacture", (
            "can-it-be-made",)),
    "inspect/calculate": (
        "Inspect", "Calculate", (
            "hand-checks", "tolerance-stack-up",)),
    "inspect/selection-filter": (
        "Inspect", "Selection Filter", (
            "body", "face", "edge", "vertex",)),
    "tools-model/measure": (
        "Tools Model", "Measure", (
            "measure",)),
    "tools-model/material-and-appearance": (
        "Tools Model", "Material and Appearance", (
            "adjust",)),
    "tools-model/options": (
        "Tools Model", "Options", (
            "application-options", "document-settings",)),
    "manage/update": (
        "Manage", "Update", (
            "roll-to-end", "update-links", "undo", "redo", "delete-feature",)),
    "manage/parameters": (
        "Manage", "Parameters", (
            "parameters", "customize", "iclogic", "code-feature", "why",)),
    "manage/machining": (
        "Manage", "Machining", (
            "3d-milling", "machine",)),
    "manage/library": (
        "Manage", "Library", (
            "add-to-library",)),
    "manage/versions": (
        "Manage", "Versions", (
            "versions",)),
    "manage-assembly/productivity": (
        "Manage Assembly", "Productivity", (
            "save-and-replace", "representations",)),
    "manage-assembly/manage": (
        "Manage Assembly", "Manage", (
            "bill-of-materials", "update-all", "update-links", "parameters",
            "icproperties", "iclogic",)),
    "environments/begin": (
        "Environments", "Begin", (
            "studio", "strength-and-more", "airflow", "motion", "free-mode",)),
    "studio/render": (
        "Studio", "Render", (
            "render-image", "render-animation",)),
    "studio/animate": (
        "Studio", "Animate", (
            "animation-timeline", "components", "fade", "constraints",
            "parameters", "exploded-view", "camera",)),
    "studio/manage": (
        "Studio", "Manage", (
            "new-animation", "rename", "delete-animation",)),
    "simulation/manage": (
        "Simulation", "Manage", (
            "create-study", "rename", "delete-study",)),
    "simulation/constraints": (
        "Simulation", "Constraints", (
            "fixed", "pin", "frictionless", "glued", "lands-on",)),
    "simulation/loads": (
        "Simulation", "Loads", (
            "force", "pressure", "moment", "bearing-load", "wind", "water",
            "bolt", "gravity",)),
    "simulation/heat": (
        "Simulation", "Heat", (
            "temperature", "heat-source", "cooling",)),
    "simulation/mesh": (
        "Simulation", "Mesh", (
            "mesh-settings",)),
    "simulation/solve": (
        "Simulation", "Solve", (
            "simulate",)),
    "simulation/result": (
        "Simulation", "Result", (
            "show-result",)),
    "airflow/manage": (
        "Airflow", "Manage", (
            "create-study", "rename", "delete-study",)),
    "airflow/openings": (
        "Airflow", "Openings", (
            "fan", "vent",)),
    "airflow/heat": (
        "Airflow", "Heat", (
            "heat-source",)),
    "airflow/grid": (
        "Airflow", "Grid", (
            "fineness",)),
    "airflow/solve": (
        "Airflow", "Solve", (
            "simulate",)),
    "airflow/result": (
        "Airflow", "Result", (
            "show-result",)),
    "motion/manage": (
        "Motion", "Manage", (
            "create-study", "rename", "delete-study",)),
    "motion/make-it-move": (
        "Motion", "Make It Move", (
            "motor", "pusher", "spring", "force",)),
    "motion/world": (
        "Motion", "World", (
            "surroundings",)),
    "motion/solve": (
        "Motion", "Solve", (
            "simulate",)),
    "motion/result": (
        "Motion", "Result", (
            "show-result",)),
    "view/visibility": (
        "View", "Visibility", (
            "origin", "section-view", "separate-colors-unique-component",
            "separate-colors", "centre-of-gravity", "frame-time",)),
    "view/appearance": (
        "View", "Appearance", (
            "shaded-with-edges", "render", "adjust", "lighting-default",
            "orthographic", "perspective", "object-shadows",)),
    "view/navigate": (
        "View", "Navigate", (
            "fit-all", "home", "front", "top", "right", "look-at",
            "zoom-selected", "previous-view", "next-view", "space-mouse",)),
}

# a button whose caption changed: its id -> what the caption reads as now
RENAMED: Dict[str, str] = {
    # types in the Place Constraint window now, not buttons of their own
    "assemble/relationships/%s" % kind: "constrain"
    for kind in ("flush", "insert", "angle", "tangent", "parallel")}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def read(place: str) -> Optional[Tuple[str, str, str]]:
    """(tab, panel, button) of a place, the button "" for a panel's own;
    None for one there is not."""
    parts = place.strip().strip("/").split("/")
    held = PANELS.get("/".join(parts[:2]))
    if held is None or len(parts) > 3:
        return None
    button = parts[2] if len(parts) == 3 else ""
    if button and button not in held[2]:
        return None
    return held[0], held[1], RENAMED.get("/".join(parts), button)
