"""How a part gets made: plasma, saw, CNC milling, a 3D printer, bought in.

Kept as one of the part's own properties, "Process", so it travels with the
part into every assembly and every parts list, and is typed or picked in the
Bill of Materials like any other column.  A part that has not been told
gets a guess, from what it is built of:

    sheet metal               Plasma, or Plasma + bending when it has bends
    a frame member or pipe    Saw
    a standard part           Bought, and so is a model only imported
    a flat plate              Plasma: one thin prism, much wider than thick
    anything else             CNC milling

The guess is only a starting point.  A tube may as well go to a tube laser,
a bushing to a 3D printer; picking it in the list says so for good.
"""

from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

PROPERTY = "Process"

PLASMA = "Plasma"
PLASMA_BEND = "Plasma + bending"
TUBE_LASER = "Tube laser"
SAW = "Saw"
MILLING = "CNC milling"
LATHE = "Lathe"
PRINT = "3D print"
BOUGHT = "Bought"
WELDMENT = "Weldment"
ASSEMBLY = "Assembly"
OTHER = "Other"

# in the order the list offers them
CHOICES = (PLASMA, PLASMA_BEND, TUBE_LASER, SAW, MILLING, LATHE, PRINT,
           BOUGHT, WELDMENT, OTHER)

SHEET = {"sheet_face", "flange", "hem", "fold", "contour_flange",
         "corner_seam"}
BENDS = {"flange", "hem", "fold", "contour_flange"}
MEMBERS = {"frame_member", "frame_ends", "pipe_run"}
# what a flat plate may be made of and still be one
PLATE = {"sketch", "workplane", "workaxis", "extrude", "hole", "chamfer",
         "fillet", "pattern", "mirror"}

# a plate is no thicker than this, and this many times wider than thick
PLATE_THICKEST = 30.0
PLATE_RATIO = 3.0

_GUESSES: Dict[Tuple, Tuple[str, str]] = {}


def chosen(properties: Optional[dict]) -> str:
    """The process a part has been given, or "" when it has none."""
    if not isinstance(properties, dict):
        return ""
    return str(properties.get(PROPERTY, "") or "").strip()


def guess(path: str, library=None) -> Tuple[str, str]:
    """(process, why) for the part at ``path``, from what it is built of.
    The shape is looked at only to tell a plate from a block, and only
    when a library is given to build it with."""
    if not path or not os.path.exists(path):
        return "", ""
    try:
        stamp = os.stat(path)
    except OSError:
        return "", ""
    key = (os.path.normcase(os.path.abspath(path)), stamp.st_mtime_ns,
           stamp.st_size, library is not None)
    held = _GUESSES.get(key)
    if held is not None:
        return held
    found = _guess(path, library)
    _GUESSES[key] = found
    return found


def _guess(path: str, library) -> Tuple[str, str]:
    from . import fileformat
    try:
        kind = fileformat.peek(path).type
    except Exception:
        return "", ""
    if kind == fileformat.ASSEMBLY:
        return ASSEMBLY, "an assembly"
    if kind != fileformat.PART:
        return "", ""
    try:
        geometry = fileformat.read(path).geometry or {}
    except Exception:
        return "", ""
    return from_geometry(geometry, (lambda: library.shape(path))
                         if library is not None else None)


def from_geometry(geometry: dict, shape_of=None) -> Tuple[str, str]:
    """The guess, from a part's stored geometry; ``shape_of`` builds its
    body when the guess needs to look at it."""
    if geometry.get("standard_part"):
        return BOUGHT, "a standard part"
    kinds = {f.get("type", "") for f in geometry.get("features", [])
             if isinstance(f, dict) and not f.get("suppressed")}
    if not kinds - {"sketch", "workplane", "workaxis", ""}:
        return "", "a layout with nothing to make"
    types = [f.get("type", "") for f in geometry.get("features", [])
             if isinstance(f, dict) and not f.get("suppressed")]
    present = set(types)
    if geometry.get("sheet_metal") or present & SHEET:
        if present & BENDS:
            return PLASMA_BEND, "sheet metal with bends"
        return PLASMA, "flat sheet metal"
    if present & MEMBERS:
        return SAW, "a frame member"
    if present == {"pipe_fitting"} or present == {"pipe_fitting", "sketch"}:
        return BOUGHT, "a pipe fitting"
    if "import" in present and present <= {"import", "workplane",
                                           "workaxis", "move"}:
        return BOUGHT, "a model brought in from a file, a supplier's part"
    if present and present <= PLATE and shape_of is not None:
        try:
            shape = shape_of()
        except Exception:
            shape = None
        if shape is not None and is_plate(shape):
            return PLASMA, "a flat plate"
    return MILLING, "a solid part"


def is_plate(shape) -> bool:
    """Whether a body is a flat plate: thin one way, a straight prism that
    way, and much wider than it is thick."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    if box.IsVoid():
        return False
    x0, y0, z0, x1, y1, z1 = box.Get()
    size = sorted(((x1 - x0, 0), (y1 - y0, 1), (z1 - z0, 2)))
    thick, axis = size[0]
    if thick <= 1e-6 or thick > PLATE_THICKEST:
        return False
    if size[1][0] < PLATE_RATIO * thick:
        return False
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    volume = abs(props.Mass())
    if volume <= 0:
        return False
    # a prism: its biggest face across the thin way, times the thickness,
    # is its volume (a chamfer or a blind hole takes a little off)
    return _largest_flat_face(shape, axis) * thick <= volume * 1.12


def _largest_flat_face(shape, axis: int) -> float:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    best = 0.0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())
        explorer.Next()
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() != GeomAbs_Plane:
            continue
        normal = surface.Plane().Axis().Direction()
        if abs((normal.X(), normal.Y(), normal.Z())[axis]) < 0.999:
            continue
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props)
        best = max(best, abs(props.Mass()))
    return best
