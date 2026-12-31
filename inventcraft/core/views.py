"""Generating a drawing's views from the models it references.

The document says what the views *are*; this works out what they look like.
It is the only place that loads a referenced file, so a drawing that is
merely being read - printed, exported, listed - never touches a model at
all: the cached projections in the file are enough.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape

from . import bom, drawing, fileformat, hlr, kernel, partial, projcache
from .drawing import (
    AUXILIARY, BASE, DETAIL, DrawingDocument, DrawingReport, PROJECTED,
    SECTION, Sheet, View, WITH_HIDDEN,
)
from .naming import ShapeRef
from .parts import PartLibrary

# what says nothing about a view turned another way, unless it is tied to
# the model: words, symbols and balloons are left alone
TURNED_LOOSE = (drawing.LINEAR, drawing.ALIGNED, drawing.ANGULAR,
                drawing.RADIUS, drawing.DIAMETER, drawing.ORDINATE,
                drawing.CENTRE_MARK, drawing.CENTRELINE)


def _pieces_of(shape) -> List[TopoDS_Shape]:
    """What a compound holds, one for each, compounds in it left closed."""
    from OCP.TopoDS import TopoDS_Iterator
    out, children = [], TopoDS_Iterator(shape)
    while children.More():
        out.append(children.Value())
        children.Next()
    return out


def _shade_tones(colour: str):
    try:
        rgb = tuple(int(colour[i:i+2], 16) for i in (1, 3, 5))
    except (TypeError, ValueError):
        return hlr.TONES
    return tuple("#" + "".join("%02x" % round(c * light) for c in rgb)
                 for light in (1.0, 0.89, 0.76))


def _unit(v: Sequence[float]) -> Tuple[float, float, float]:
    n = math.sqrt(sum(float(c) * float(c) for c in v))
    if n < 1e-12:
        return (0.0, 0.0, 1.0)
    return (float(v[0]) / n, float(v[1]) / n, float(v[2]) / n)


def _cross(a: Sequence[float], b: Sequence[float]
           ) -> Tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _negate(v: Sequence[float]) -> Tuple[float, float, float]:
    return (-v[0], -v[1], -v[2])


def orientation_of(view: View) -> Tuple[Tuple[float, float, float],
                                        Tuple[float, float, float]]:
    """Which way a base view looks, and which way is up on the paper."""
    if len(view.direction) >= 3 and len(view.up) >= 3:
        return (_unit(view.direction), _unit(view.up))
    return hlr.ORIENTATIONS.get(view.orientation, hlr.ORIENTATIONS["front"])


def projected_orientation(parent_dir: Sequence[float],
                          parent_up: Sequence[float],
                          dx: float, dy: float,
                          angle: str = drawing.FIRST_ANGLE
                          ) -> Tuple[Tuple[float, float, float],
                                     Tuple[float, float, float]]:
    """Which way a projected view looks, from where it was dragged.

    Third angle puts the view on the side you looked from: drag right and
    you get the right-hand side, because that is where you were standing.
    First angle puts it on the far side, which is why an ISO drawing's right
    view sits on the left.  One sign, and the whole sheet changes meaning.

    A diagonal drag is not an orthographic view at all; it is the isometric,
    and it is handled by the caller.
    """
    look = _unit(parent_dir)
    up = _unit(parent_up)
    right = _unit(_cross(up, _negate(look)))   # across the page, to the right

    flip = 1.0 if angle == drawing.THIRD_ANGLE else -1.0
    if abs(dx) >= abs(dy):
        if dx == 0:
            return (look, up)
        side = math.copysign(1.0, dx) * flip
        # standing to the right of the part means looking back along -right
        return (_unit([-side * c for c in right]), up)

    side = math.copysign(1.0, dy) * flip
    # standing above means looking down; what was the viewing direction
    # becomes the up direction on the new page
    new_look = _unit([-side * c for c in up])
    new_up = _unit([side * c for c in look])
    return (new_look, new_up)


def iso_orientation(parent_dir: Sequence[float],
                    parent_up: Sequence[float], dx: float, dy: float
                    ) -> Tuple[Tuple[float, float, float],
                               Tuple[float, float, float]]:
    """The isometric a view dragged off a corner of its parent shows.

    Taken from the parent, not from the model's own axes: off the top
    right of a front view it is the model seen from the front, the right
    and above, and off the top right of a top view it is the top view
    tipped the same way.  The corner it is put towards is the corner it is
    seen from, so turning the parent turns it too.
    """
    look = _unit(parent_dir)
    up = _unit(parent_up)
    right = _unit(_cross(up, _negate(look)))
    sx = math.copysign(1.0, dx)
    sy = math.copysign(1.0, dy)
    direction = _unit([look[i] - sx * right[i] - sy * up[i]
                       for i in range(3)])
    along = sum(up[i] * direction[i] for i in range(3))
    new_up = _unit([up[i] - along * direction[i] for i in range(3)])
    return (direction, new_up)


def outline(box: Sequence[float], direction: Sequence[float],
            up: Sequence[float]) -> Tuple[float, float]:
    """How big a model's box looks from this direction: across, and up.

    Its eight corners projected onto the page.  Cheap, so a view can be
    shown where it will land while the cursor is still moving, long before
    its lines have been worked out.
    """
    look = _unit(direction)
    up = _unit(up)
    right = _unit(_cross(up, _negate(look)))
    across, upward = [], []
    for x in (box[0], box[3]):
        for y in (box[1], box[4]):
            for z in (box[2], box[5]):
                across.append(x * right[0] + y * right[1] + z * right[2])
                upward.append(x * up[0] + y * up[1] + z * up[2])
    return (max(across) - min(across), max(upward) - min(upward))


def named_orientation(direction: Sequence[float], setup=None) -> str:
    """Which standard view looks this way, "front" and so on, or "".

    ``setup`` is the model's own Front and Top (core.viewsetup), when it
    has moved them; the names follow it."""
    look = _unit(direction)
    for name in hlr.ORIENTATIONS:
        d = (setup.orientation(name)[0] if setup is not None
             else hlr.ORIENTATIONS[name][0])
        if math.dist(look, _unit(d)) < 1e-6:
            return name
    return ""


def auxiliary_orientation(parent_dir: Sequence[float],
                          parent_up: Sequence[float],
                          edge_angle_deg: float
                          ) -> Tuple[Tuple[float, float, float],
                                     Tuple[float, float, float]]:
    """Look square onto a face whose edge lies at this angle on the parent."""
    look = _unit(parent_dir)
    up = _unit(parent_up)
    right = _unit(_cross(up, _negate(look)))
    theta = math.radians(edge_angle_deg)
    # the edge direction on the parent's paper, and the view looks along its
    # normal - which is the edge turned a quarter turn
    along = _unit([right[i] * math.cos(theta) + up[i] * math.sin(theta)
                   for i in range(3)])
    new_look = _unit([right[i] * math.cos(theta + math.pi / 2.0)
                      + up[i] * math.sin(theta + math.pi / 2.0)
                      for i in range(3)])
    return (new_look, along)


# --------------------------------------------------------------- properties


_MEASURED: Dict[Any, Tuple[float, float]] = {}


def model_properties(path: str, shape: Optional[TopoDS_Shape],
                     document=None, library=None) -> Dict[str, str]:
    """What a title block can ask of a model, whether part or assembly.

    Duck-typed on purpose: a part and an assembly answer the same questions
    without either of them having to know that drawings exist.
    """
    name = os.path.splitext(os.path.basename(path))[0] if path else ""
    out = {
        "Model.Name": name,
        "Model.PartNumber": name,
        "Model.Material": "",
        "Model.Mass": "",
        "Model.Volume": "",
        "Model.Area": "",
        "Model.Units": "mm",
    }
    if document is not None:
        # what somebody typed into the part's own properties wins over the
        # file name: that is what those fields are for
        held = getattr(document, "properties", None) or {}
        # every property the part holds can be asked for by its own name,
        # {Model.Vendor} and so on; the named ones below then take over
        for prop, value in held.items():
            if str(value):
                out.setdefault("Model." + str(prop), str(value))
        for key, prop in (("Model.Name", "Title"),
                          # as the generators and agents spell it, and then
                          # as the window does, which wins
                          ("Model.PartNumber", "Part Number"),
                          ("Model.PartNumber", "PartNumber"),
                          ("Model.Designer", "Designer")):
            if held.get(prop):
                out[key] = str(held[prop])
        out["Model.Material"] = str(getattr(document, "material", "") or "")
        out["Model.Units"] = str(getattr(document, "units", "mm") or "mm")
        number = ""
        params = getattr(document, "params", None)
        if params is not None:
            try:
                scope = params.scope()
                if "part_number" in scope:
                    number = "%g" % scope["part_number"]
            except Exception:
                number = ""
        if number:
            out["Model.PartNumber"] = number

    if shape is not None and not shape.IsNull():
        # measured once per file as it stands: every drawing rebuild asked
        # again, and on a big assembly that was a good part of the rebuild
        try:
            stamp = os.stat(path)
            key = (os.path.normcase(os.path.abspath(path)),
                   stamp.st_mtime_ns, stamp.st_size, id(shape))
        except (OSError, TypeError):
            key = None
        held = _MEASURED.get(key) if key else None
        if held is None:
            try:
                held = (kernel.volume(shape), kernel.surface_area(shape))
            except Exception:
                held = None
            if key and held is not None:
                if len(_MEASURED) > 256:
                    _MEASURED.clear()
                _MEASURED[key] = held
        if held is not None:
            volume, area = held
            out["Model.Volume"] = "%.1f cm3" % (volume / 1000.0)
            out["Model.Area"] = "%.1f cm2" % (area / 100.0)
            mass = None
            if getattr(document, "occurrences", None) is not None:
                # an assembly weighs what its parts weigh, each in its
                # own material, not its volume in one density
                try:
                    from . import bom
                    mass = bom.mass_grams(path, library)
                except Exception:
                    mass = None
            if mass is None:
                density = float(getattr(document, "density", 1.0) or 1.0)
                mass = volume / 1000.0 * density
            out["Model.Mass"] = "%.1f g" % mass
    return out


def files_now(path: str, unsaved=()) -> List[List[str]]:
    """What a model is made of as its files stand: the name of each, and
    what it holds, nothing for one it places that is not there.  An
    assembly is not written when a part in it is.  By name and not by
    folder, so a project copied somewhere else is still what was drawn.
    ``unsaved`` are files drawn as their tabs have them, which is not what
    they hold."""
    from .parts import made_of
    return sorted([name, _held_by(where, unsaved) if where else ""]
                  for name, where in made_of(path))


def _held_by(path: str, unsaved=()) -> str:
    if unsaved and os.path.normcase(os.path.abspath(path)) in unsaved:
        return "unsaved"
    return drawing.file_hash(path)


def files_key(path: str, base: str) -> str:
    """Where a drawing keeps files_now of a model, seen from its folder."""
    try:
        place = os.path.relpath(path, base) if base else path
    except ValueError:                  # on another drive
        place = path
    return "files|" + os.path.normcase(place).replace("\\", "/")


def written_after(path: str, when: float) -> List[str]:
    """The files a model is made of that were written later than that, by
    more than the moment it takes to save or unpack them together."""
    from .parts import made_of
    out = []
    for name, where in made_of(path):
        try:
            if where and os.path.getmtime(where) > when + 2.0 \
                    and name not in out:
                out.append(name)
        except OSError:
            pass
    return sorted(out)


def _age(doc: DrawingDocument, known: str) -> Optional[float]:
    """When the lines of a model were drawn at the latest, for a drawing
    that keeps no list of its files: the time of its own file."""
    try:
        held = json.loads(known) if known else None
        if isinstance(held, dict):
            return float(held["before"])
        if held is None and doc.path:
            return os.path.getmtime(doc.path)
    except (KeyError, TypeError, ValueError, OSError):
        pass
    return None


def note_age(doc: DrawingDocument) -> None:
    """Before a drawing with no list of its files is written again: how old
    its lines are, which the new file would no longer tell."""
    for sheet in doc.sheets:
        for view in sheet.views:
            if view.kind != BASE or not view.ref.path \
                    or view.projection is None or not doc.path:
                continue
            path = view.ref.resolve(doc.base_dir)
            if not path:
                continue
            key = files_key(path, doc.base_dir)
            if key not in doc.hashes:
                when = _age(doc, "")
                if when is not None:
                    doc.hashes[key] = json.dumps({"before": when})


def files_since(known: str, now: List[List[str]]
                ) -> Tuple[List[str], List[str]]:
    """The names of the files that are not as they were, and of those the
    model still places that are not there any more.  For a drawing from
    before this was kept only the second can be told.  One it does not
    place now was taken out or replaced, which changed the assembly that
    placed it."""
    try:
        was = json.loads(known) if known else None
    except ValueError:
        was = None
    if not isinstance(was, list):
        # one that is not there may have been drawn
        return [], sorted({row[0] for row in now if not row[1]})
    there = {row[0] for row in was if row[1]}
    changed = sorted({row[0] for row in now if row not in was})
    lost = sorted({row[0] for row in now if not row[1]} & there)
    return changed, lost


def load_model(path: str, library: PartLibrary):
    """The body and the document behind a reference, or (None, None)."""
    from .assembly import AssemblyDocument
    from .document import Document

    shape = library.shape(path)
    document = None
    try:
        kind = fileformat.peek(path).type
        if kind == fileformat.ASSEMBLY:
            document = AssemblyDocument.load(path)
        else:
            document = Document.load(path)
    except Exception:
        document = None
    return shape, document


# ------------------------------------------------------------- snapping


def projected_vertices(shape, direction, up, centre=(0.0, 0.0),
                       scale: float = 1.0):
    """Every model vertex, where it lands on this view's paper.

    Returned with the index it had in the model, because that index plus a
    fingerprint is what makes a reference that survives a rebuild.
    """
    frame = hlr.camera(direction, up)
    out = []
    for index, vertex in enumerate(kernel.vertices(shape)):
        x, y = hlr.to_paper(kernel.shape_centre(vertex), frame, centre)
        out.append(((x * scale, y * scale), index))
    return out


def snap(shape, direction, up, point, centre=(0.0, 0.0), scale: float = 1.0,
         tolerance: float = 6.0):
    """The model vertex nearest a point on the paper, and a reference to it.

    Returns ``(point, ShapeRef)`` snapped to the vertex, or ``(point, None)``
    when nothing is near enough - an unanchored dimension is still a
    perfectly good dimension, it just will not follow the model.
    """
    best, best_index, best_distance = None, -1, tolerance
    for where, index in projected_vertices(shape, direction, up, centre,
                                           scale):
        distance = math.hypot(where[0] - point[0], where[1] - point[1])
        if distance < best_distance:
            best, best_index, best_distance = where, index, distance
    if best is None:
        return (list(point), None)
    pool = kernel.vertices(shape)
    return ([best[0], best[1]],
            ShapeRef.capture(pool[best_index], "vertex", best_index,
                             within=shape))


def _circle_of(edge, whole: bool = False):
    """A circular edge's centre and radius, or None for any other edge.

    ``whole`` asks for a full circle only: its centre is then also its
    middle, which is what a point tied to it is put back at.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.TopoDS import TopoDS

    try:
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        if curve.GetType() != GeomAbs_Circle:
            return None
        if whole and abs(curve.LastParameter() - curve.FirstParameter()
                         - 2.0 * math.pi) > 1e-6:
            return None
        circle = curve.Circle()
    except Exception:
        return None
    centre = circle.Location()
    return (centre.X(), centre.Y(), centre.Z()), circle.Radius()


def run_past(a, b, by: float) -> List[List[float]]:
    """A line's two ends, each moved this much further out."""
    length = math.hypot(b[0] - a[0], b[1] - a[1])
    if length < 1e-6:
        return [[a[0], a[1]], [b[0], b[1]]]
    ux, uy = (b[0] - a[0]) / length * by, (b[1] - a[1]) / length * by
    return [[a[0] - ux, a[1] - uy], [b[0] + ux, b[1] + uy]]


def snap_centre(shape, direction, up, centre, middle=(0.0, 0.0),
                scale: float = 1.0, tolerance: float = 0.05):
    """The hole or round corner centred at a point on the paper: where its
    centre is exactly, and a reference to its edge, or None.  A whole
    circle before a part of one: a slot's end, a fillet."""
    if shape is None:
        return None
    frame = hlr.camera(direction, up)
    pool = kernel.edges(shape)
    best = None
    for index, edge in enumerate(pool):
        found = _circle_of(edge)
        if found is None:
            continue
        x, y = hlr.to_paper(found[0], frame, middle)
        off = math.hypot(x * scale - centre[0], y * scale - centre[1])
        if off > tolerance:
            continue
        # the widest, for a counterbore's note to stand on its outside
        rank = (_circle_of(edge, True) is None, round(off, 6), -found[1])
        if best is None or rank < best[0]:
            best = (rank, index, (x * scale, y * scale))
    if best is None:
        return None
    return best[2], _hole_ref(shape, pool[best[1]], best[1])


def _hole_ref(shape, edge, index: int) -> ShapeRef:
    """A reference to a circle that knows what made it, where the part
    does: a hole moved in its sketch is still that hole, however far."""
    ref = ShapeRef.capture(edge, "edge", index, within=shape)
    try:
        ref.attach_roles(shape, edge)
    except Exception:
        pass                # followed by where it is, then
    return ref


def tie_hole_note(note, shape, direction, up, centre, middle=(0.0, 0.0),
                  scale: float = 1.0) -> None:
    """Tie a hole's note to the hole centred at ``centre``: its arrow goes
    where the hole goes and its text is read again with the model.  The
    arrow stays on the hole's edge if that is where it is."""
    note.read = note.text       # the model's words, tied to it or not
    tip = note.points[0]
    out = math.dist(tip, centre)
    ref = (snap_circle(shape, direction, up, centre, out, middle, scale)
           if out > 0.05 else None)
    if ref is None:
        found = snap_centre(shape, direction, up, centre, middle, scale)
        if found is None:
            return
        ref = found[1]
    note.anchors = [ref]
    note.follow = ["rim:%.3f" % math.degrees(math.atan2(
        tip[1] - centre[1], tip[0] - centre[0]))] if out > 0.05 else []


def snap_circle(shape, direction, up, centre, radius, middle=(0.0, 0.0),
                scale: float = 1.0, tolerance: float = 0.05,
                whole: bool = False):
    """The model circle seen as this one on the paper, and a reference to it.

    A diameter tied to it follows the hole when the hole changes; one that
    finds nothing, a circle seen at a slant, is still a dimension, it only
    stays the size it was.  ``radius`` None takes any circle centred there,
    for a dimension measured from a hole's centre.
    """
    if shape is None:
        return None
    frame = hlr.camera(direction, up)
    for index, edge in enumerate(kernel.edges(shape)):
        found = _circle_of(edge, whole)
        if found is None:
            continue
        where, r = found
        x, y = hlr.to_paper(where, frame, middle)
        if (math.hypot(x * scale - centre[0], y * scale - centre[1])
                <= tolerance and (radius is None
                                  or abs(r * scale - radius) <= tolerance)):
            return _hole_ref(shape, edge, index)
    return None


def round_features(shape, direction, up, middle=(0.0, 0.0),
                   scale: float = 1.0) -> List[Tuple]:
    """Every round face seen end on: (centre, radius, how far round it goes
    in degrees), in the view's own millimetres.  A hole split by a seam or
    a keyway is one of them; two ends of a slot are two, 180 each."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.TopoDS import TopoDS

    d = _unit(direction)
    frame = hlr.camera(direction, up)
    turned: Dict[Tuple, List] = {}
    for face in (kernel.faces(shape) if shape is not None else ()):
        try:
            surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
            if surface.GetType() != GeomAbs_Cylinder:
                continue
            cylinder = surface.Cylinder()
        except Exception:
            continue
        a = cylinder.Axis().Direction()
        if abs(a.X() * d[0] + a.Y() * d[1] + a.Z() * d[2]) <= 0.999:
            continue
        loc = cylinder.Location()
        x, y = hlr.to_paper((loc.X(), loc.Y(), loc.Z()), frame, middle)
        r = cylinder.Radius()
        key = (round(x, 3), round(y, 3), round(r, 4))
        held = turned.setdefault(key, [(x * scale, y * scale), r * scale,
                                       set()])
        # which of 360 directions from the centre the face is in: two
        # faces one above the other cover the same ones, and count once
        u0, u1 = surface.FirstUParameter(), surface.LastUParameter()
        v = surface.FirstVParameter()
        steps = max(1, int(round(math.degrees(u1 - u0))))
        for k in range(steps):
            p = surface.Value(u0 + (u1 - u0) * (k + 0.5) / steps, v)
            px, py = hlr.to_paper((p.X(), p.Y(), p.Z()), frame, middle)
            held[2].add(int(math.floor(math.degrees(
                math.atan2(py - y, px - x)))) % 360)
    return [(centre, r, len(seen)) for centre, r, seen in turned.values()]


def bolt_circles(marks, scale: float = 1.0):
    """The rings holes of one size stand on, three or more, evenly spaced:
    ``[((x, y), radius)]`` on the view's paper, from its centre marks."""
    out = []
    sizes: Dict[float, List] = {}
    for centre, reach in marks:
        sizes.setdefault(round(reach, 3), []).append(centre)
    for spots in sizes.values():
        n = len(spots)
        if n < 3 or n > 200:
            continue
        cx = sum(p[0] for p in spots) / n
        cy = sum(p[1] for p in spots) / n
        away = [math.dist(p, (cx, cy)) for p in spots]
        r = sum(away) / n
        if r < 1e-6 or max(abs(a - r) for a in away) > 0.01 * scale + 1e-3:
            continue
        turns = sorted(math.degrees(math.atan2(p[1] - cy, p[0] - cx)) % 360
                       for p in spots)
        steps = [(b - a) % 360 for a, b in zip(turns, turns[1:]
                                               + [turns[0] + 360])]
        # four in a rectangle stand on a ring too, but nobody drew one
        if max(steps) - min(steps) < 0.5:
            out.append(((cx, cy), r))
    return out


def centre_features(shape, direction, up, middle=(0.0, 0.0),
                    scale: float = 1.0, overhang: float = 2.0,
                    smallest: float = 0.0, largest: float = 0.0):
    """Inventor's Automated Centerlines for one view: a centre mark on
    every hole and round boss seen end on, and a centre line down every
    one seen from the side.

    Returns ``(marks, lines)``: marks as ((x, y), half length) on the
    view's paper, lines as two points on it, each run ``overhang``
    millimetres past what it marks, as a drawing has them.  Only what is
    between ``smallest`` and ``largest`` across, in the part's own
    millimetres; 0 is no limit.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.TopoDS import TopoDS

    if shape is None:
        return [], []
    d = _unit(direction)
    frame = hlr.camera(direction, up)
    marks, lines = [], []
    # a fillet's corner is not a hole: only what goes half way round or
    # more, a hole, a boss, the end of a slot, has its centre marked
    whole = {(round(c[0], 2), round(c[1], 2), round(r, 3))
             for c, r, sweep in round_features(shape, direction, up, middle,
                                               scale) if sweep >= 175}

    def paper(p):
        x, y = hlr.to_paper(p, frame, middle)
        return (x * scale, y * scale)

    for face in kernel.faces(shape):
        try:
            surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
            if surface.GetType() != GeomAbs_Cylinder:
                continue
            cylinder = surface.Cylinder()
        except Exception:
            continue
        axis = cylinder.Axis()
        a = axis.Direction()
        a = (a.X(), a.Y(), a.Z())
        loc = axis.Location()
        loc = (loc.X(), loc.Y(), loc.Z())
        r = cylinder.Radius() * scale
        across = cylinder.Radius() * 2.0
        if across < smallest - 1e-6 or 0 < largest < across - 1e-6:
            continue
        along = sum(a[i] * d[i] for i in range(3))
        if abs(along) > 0.999:
            centre = paper(loc)
            if not any(abs(r - w[2]) < 2e-3 and math.dist(centre, w[:2])
                       < 0.02 for w in whole):
                continue
            reach = r + overhang
            if not any(math.dist(centre, m[0]) < 1e-3
                       and abs(m[1] - reach) < 1e-3 for m in marks):
                # the biggest of several circles round one centre, a
                # counterbore's, is the one marked
                same = [m for m in marks if math.dist(centre, m[0]) < 1e-3]
                if same:
                    if reach > same[0][1]:
                        marks.remove(same[0])
                        marks.append((centre, reach))
                else:
                    marks.append((centre, reach))
        elif abs(along) < 1e-3:
            v0, v1 = surface.FirstVParameter(), surface.LastVParameter()
            p0 = [loc[i] + a[i] * v0 for i in range(3)]
            p1 = [loc[i] + a[i] * v1 for i in range(3)]
            s, e = paper(p0), paper(p1)
            length = math.dist(s, e)
            if length < 1e-6:
                continue
            ux, uy = (e[0] - s[0]) / length, (e[1] - s[1]) / length
            s = (s[0] - ux * overhang, s[1] - uy * overhang)
            e = (e[0] + ux * overhang, e[1] + uy * overhang)
            merged = False
            for i, (q0, q1) in enumerate(lines):
                # one line down a shaft of several diameters, not one each
                cross = abs((q0[0] - s[0]) * uy - (q0[1] - s[1]) * ux)
                lx, ly = q1[0] - q0[0], q1[1] - q0[1]
                parallel = abs(lx * uy - ly * ux) < 1e-6 * max(
                    1.0, math.hypot(lx, ly))
                if parallel and cross < 1e-3:
                    ts = sorted([(p[0] * ux + p[1] * uy, p)
                                 for p in (q0, q1, s, e)])
                    lines[i] = (ts[0][1], ts[-1][1])
                    merged = True
                    break
            if not merged:
                lines.append((s, e))
    return marks, lines


def _mm(value: float) -> str:
    text = ("%.2f" % value).rstrip("0").rstrip(".")
    return text or "0"


def fastener_callout(diameter: float, slack: float = 0.02) -> str:
    """What screw a hole of this size is for, as a callout's tail: an
    ISO 273 clearance hole or an ISO tap drill, to within ``slack``.  A
    printed hole opened up by a material's offset still reads as its
    screw's.  Empty for a hole that is for no screw."""
    from .generators import CLEARANCE, SIZES, TAP_DRILL
    for size in SIZES:
        if abs(TAP_DRILL[size] - diameter) <= slack:
            return ", %s tap drill" % size
    # the ISO 273 sizes as they are: a printed hole's own allowance is
    # not guessed at, or a plain 6 mm hole reads as a 5.8 mm M5 one
    found = [size for size in SIZES
             if any(abs(c - diameter) <= slack for c in CLEARANCE[size])]
    return ", %s clearance" % found[0] if len(found) == 1 else ""


def _cone_ends(surface):
    """A cone's two ends, the narrow one first: (radius, centre) each."""
    cone = surface.Cone()
    slant, base = cone.SemiAngle(), cone.RefRadius()
    ends = [(abs(base + v * math.sin(slant)), v * math.cos(slant))
            for v in (surface.FirstVParameter(), surface.LastVParameter())]
    ends.sort()
    axis = cone.Axis()
    o, a = axis.Location(), axis.Direction()
    return [(r, [o.X() + a.X() * h, o.Y() + a.Y() * h, o.Z() + a.Z() * h])
            for r, h in ends]


def _drill_point(surface):
    """A cone that closes to its apex, as (the centre of its open end, the
    apex, the radius there); None for a countersink or a taper."""
    (narrow, apex), (wide, rim) = _cone_ends(surface)
    if narrow > 1e-6 or wide <= 1e-6:
        return None
    return rim, apex, wide


def _sink_at(flares, sinks, radius: float, ends):
    """Measured opening radius, depth and included angle of a known sink."""
    for sink in sinks:
        if abs(sink.bore - radius) > 1e-4:
            continue
        for (narrow, at), (wide, rim) in flares:
            if abs(narrow - radius) < 1e-4 and abs(wide - sink.wide) < 1e-3 \
                    and any(math.dist(at, end) < 1e-3 for end in ends):
                depth = math.dist(at, rim)
                angle = math.degrees(2 * math.atan2(wide - narrow, depth))
                # Equal openings can have different tools. Match the flank
                # as well, so a chamfer is not labelled as a countersink.
                if abs(angle - sink.angle) < 1e-3:
                    return wide, depth, angle
    return None


def hole_notes(shape, direction, up, middle=(0.0, 0.0), scale: float = 1.0,
               centres_out=None, infer_fasteners=True, threads=()):
    """Inventor's Hole Notes for one view, read off the model: every hole
    seen end on, grouped by size, with its note.

    Returns ``[(text, (x, y) on the circle, count)]``. A hole is THRU when
    there is no material past either end of it, otherwise its depth is
    given; a wider, shallower hole round the same axis is its counterbore.
    ``threads`` are the part's threaded bores (threads.callouts_of): one of
    those is called by its thread, with its drill after it, as Inventor's
    is: M8x1.25 DEPTH 12 (Ø6.8 DEPTH 16).  The part's countersinks come
    with them (threads.Sink): Ø5 THRU  CSK Ø10 X 90°.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder
    from OCP.TopoDS import TopoDS

    if shape is None:
        return []
    d = _unit(direction)
    frame = hlr.camera(direction, up)
    bores = []                  # (axis point, axis, radius, v0, v1)
    points = []                 # a drill's: (rim centre, apex, radius)
    flares = []                 # a cone's ends that is no drill's point
    from .requirements import circular_faces, cylinder_facts
    for face in kernel.faces(shape):
        surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
        if surface.GetType() == GeomAbs_Cone:
            found = _drill_point(surface)
            if found is not None:
                points.append(found)
            else:
                flares.append(_cone_ends(surface))
    for face in circular_faces(shape):
        # A ring's outer cylinder also has an empty axis. Only inward
        # facing walls can be bores, including the step of a counterbore.
        facts = cylinder_facts(face)
        if not facts or not facts["hole"]:
            continue
        try:
            surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
            if surface.GetType() != GeomAbs_Cylinder:
                continue
            cylinder = surface.Cylinder()
        except Exception:
            continue
        axis = cylinder.Axis()
        a = axis.Direction()
        a = (a.X(), a.Y(), a.Z())
        if abs(sum(a[i] * d[i] for i in range(3))) < 0.999:
            continue
        loc = axis.Location()
        loc = (loc.X(), loc.Y(), loc.Z())
        v0, v1 = sorted((surface.FirstVParameter(), surface.LastVParameter()))
        mid = [loc[i] + a[i] * (v0 + v1) / 2 for i in range(3)]
        # a hole has nothing on its axis; a boss is solid there
        if kernel.point_inside(shape, mid):
            continue
        # the same bore met twice, split by a seam, counts once
        if any(abs(b[2] - cylinder.Radius()) < 1e-6
               and math.dist(b[0], loc) < 1e-6 and abs(b[3] - v0) < 1e-6
               for b in bores):
            continue
        bores.append((loc, a, cylinder.Radius(), v0, v1))

    def axis_key(b):
        x, y = hlr.to_paper(b[0], frame, middle)
        return (round(x, 4), round(y, 4))

    holes = {}
    for b in bores:
        holes.setdefault(axis_key(b), []).append(b)

    notes = {}
    for key, group in holes.items():
        group.sort(key=lambda b: b[2])
        hole = group[0]
        loc, a, r, v0, v1 = hole
        span = (min(b[3] for b in group), max(b[4] for b in group))
        step = 0.05
        past = [[loc[i] + a[i] * (span[0] - step) for i in range(3)],
                [loc[i] + a[i] * (span[1] + step) for i in range(3)]]
        for end, sample, way in ((span[0], 0, -step), (span[1], 1, step)):
            # a drill's point there is air as well: look past its apex, or a
            # blind hole reads as THRU
            rim = [loc[i] + a[i] * end for i in range(3)]
            for at_rim, apex, wide in points:
                if abs(wide - r) < 1e-4 and math.dist(at_rim, rim) < 1e-4:
                    past[sample] = [apex[i] + a[i] * way for i in range(3)]
        through = not any(kernel.point_inside(shape, p) for p in past)
        text = "%s%s" % ("\u00d8", _mm(2 * r))
        sink = _sink_at(flares, [s for s in threads if hasattr(s, "wide")],
                        r, [[loc[i] + a[i] * end for i in range(3)]
                            for end in (v0, v1)])
        # a countersunk hole is as deep as it goes in from the face
        run = " THRU" if through else " DEPTH %s" % _mm(
            v1 - v0 + (sink[1] if sink else 0.0))
        tapped = next((c for c in threads if c.fits(loc, a, r)), None)
        if tapped is None:
            text += run
        else:
            # A forming pilot has no pre-cut thread or separate thread depth.
            deep = (tapped.mark.length if tapped.mark else 0) or (v1 - v0)
            whole = deep > v1 - v0 - 0.05
            major = re.match(r"M([\d.]+)", tapped.text)
            drilled = "" if whole else run
            if major and float(major.group(1)) <= 2 * r + 0.05:
                # drawn at the thread's own size: that is not its drill
                text = "" if whole else " (HOLE%s)" % run
            else:
                text = " (%s%s)" % (text, drilled)
            text = tapped.text + (run if whole
                                  else " DEPTH %s" % _mm(deep)) + text
        wider = [b for b in group[1:] if b[2] > r + 1e-6]
        if wider:
            bore = wider[-1]
            text += "  CBORE %s%s DEPTH %s" % ("\u00d8", _mm(2 * bore[2]),
                                               _mm(bore[4] - bore[3]))
        if sink:
            text += "  CSK \u00d8%s X %s\u00b0" % (_mm(2 * sink[0]),
                                                _mm(sink[2]))
        if infer_fasteners and tapped is None:
            guess = fastener_callout(2 * r)
            # nobody taps a hole a screw's head is sunk in, either way
            if not ((sink or wider) and guess.endswith("tap drill")):
                text += guess
        centre = hlr.to_paper(loc, frame, middle)
        widest = max(b[2] for b in group)
        at = (centre[0] * scale + widest * scale * 0.7071,
              centre[1] * scale + widest * scale * 0.7071)
        spot = (centre[0] * scale, centre[1] * scale)
        if text in notes:
            notes[text][2] += 1
            notes[text][3].append(spot)
        else:
            notes[text] = [text, at, 1, [spot]]
    if centres_out is not None:
        for text, _at, n, spots in notes.values():
            label = ("%dx " % n if n > 1 else "") + text
            centres_out.extend((spot, label) for spot in spots)
    return [(("%dx " % n if n > 1 else "") + text, at, n)
            for text, at, n, _spots in notes.values()]


def counted(features, radius: float) -> str:
    """A diameter's prefix, "4x ", for how many holes and bosses of that
    size a view shows; slot ends and fillets are not any."""
    n = sum(1 for _c, r, sweep in features
            if sweep > 185 and abs(r - radius) < 1e-3 * max(1.0, radius))
    return "%dx " % n if n > 1 else ""


def hole_size(note: str) -> float:
    """The bore's size in a hole note, 0 when it says none."""
    found = re.search("Ø([\\d.]+)", note) or \
        re.search(r"\bM([\d.]+)", note)
    return float(found.group(1).rstrip(".")) if found else 0.0


def hole_note_at(shape, direction, up, middle, scale, point,
                 tolerance: float = 0.05, threads=()) -> str:
    """Inventor's Hole and Thread note for the hole whose centre is at
    ``point`` on the view, counted with the holes the same: ``4x Ø8
    THRU``. Empty when no hole is seen end on there."""
    centres = []
    hole_notes(shape, direction, up, middle, scale, centres_out=centres,
               threads=threads)
    for spot, label in centres:
        if math.dist(spot, point) <= tolerance:
            return label
    return ""


# ---------------------------------------------------------------- cutting


def half_space(shape: TopoDS_Shape, point: Sequence[float],
               normal: Sequence[float]) -> Optional[TopoDS_Shape]:
    """The part of ``shape`` behind the plane through ``point``.

    Built as an oversized box placed on the far side, because a bounded
    solid is what booleans are reliable with.  Each piece is cut on its
    own: a nut on its bolt is two solids one inside the other, and cut
    together one of them came back missing.
    """
    parts = kernel.pieces(shape)
    if len(parts) > 1:
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound
        builder, whole = BRep_Builder(), TopoDS_Compound()
        builder.MakeCompound(whole)
        n = _unit(normal)
        for part in parts:
            try:
                x0, y0, z0, x1, y1, z1 = kernel.bounding_box(part)
            except Exception:
                continue
            past = [sum((c[i] - point[i]) * n[i] for i in range(3))
                    for c in ((x, y, z) for x in (x0, x1) for y in (y0, y1)
                              for z in (z0, z1))]
            if min(past) >= 0.0:
                continue
            kept = part if max(past) <= 0.0 else half_space(part, point,
                                                            normal)
            if kept is None:
                return None
            for piece in kernel.pieces(kept):
                builder.Add(whole, piece)
        return whole
    try:
        box = kernel.bounding_box(shape)
    except Exception:
        return None
    span = max(box[3] - box[0], box[4] - box[1], box[5] - box[2], 1.0)
    reach = span * 3.0
    n = _unit(normal)

    # a frame on the plane: n is its Z, so the box can be built in local
    # coordinates and moved in one go
    from OCP.gp import gp_Ax2, gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    origin = gp_Pnt(float(point[0]), float(point[1]), float(point[2]))
    try:
        frame = gp_Ax2(origin, gp_Dir(*n))
    except Exception:
        return None
    local = BRepPrimAPI_MakeBox(
        gp_Pnt(-reach, -reach, -reach), 2 * reach, 2 * reach, reach).Shape()
    trsf = gp_Trsf()
    trsf.SetTransformation(gp_Ax3(frame), gp_Ax3())
    placed = BRepBuilderAPI_Transform(local, trsf, True).Shape()

    try:
        common = BRepAlgoAPI_Common(shape, placed)
        common.Build()
        if common.IsDone() and not common.Shape().IsNull():
            return common.Shape()
    except Exception:
        return None
    return None


# --------------------------------------------------------------- generating


class Generator:
    """Fills in every view's projection, reusing what it can."""

    def __init__(self, library: Optional[PartLibrary] = None) -> None:
        self.library = library or PartLibrary()
        # plain views drawn now are drafts (hlr.project fast), marked so
        # with view.draft for the real lines to replace them after
        self.draft = False

    def rebuild(self, doc: DrawingDocument, base_dir: Optional[str] = None,
                force: bool = False, draft: bool = False,
                handed: Optional[Dict] = None) -> DrawingReport:
        """Fill in what needs drawing.  ``draft`` draws plain views rough
        and quick; ``handed`` are projections already asked of the
        workers (exact_jobs), keyed as _hand_out keys them."""
        started = time.perf_counter()
        doc.sync_units()
        report = DrawingReport()
        base = base_dir if base_dir is not None else doc.base_dir

        models: Dict[int, Tuple[Optional[TopoDS_Shape], object, str]] = {}
        self.draft = draft
        self._files = {}
        self._old_models = set()
        try:
            self._pending = (dict(handed) if handed is not None
                             else self._hand_out(doc, base, force))
            for sheet in doc.live_sheets():
                # parents first, so a child can read what its parent
                # resolved to
                for view in self._in_order(sheet):
                    had = view.projection
                    self._one(doc, sheet, view, base, models, report, force)
                    if view.projection is not None:
                        self._settle(doc, sheet, view, view.projection)
                    if view.projection is not None and (
                            view.projection is not had
                            or getattr(view, "drawn_as", None) is None):
                        view.drawn_as = self._drawn_direction(doc, sheet,
                                                              view)
                    if view.projection is not had:
                        view.draft = getattr(view, "_drew_fast", False)
                    view._drew_fast = False
                self._reanchor(doc, sheet, models, report)
                self._recount(doc, sheet, base, models, report)
        finally:
            self.draft = False
            self._pending = {}
            self._files = None
            self._old_models = set()
        report.duration = time.perf_counter() - started
        report.ok = not report.missing and not report.errors
        doc.last_report = report
        return report

    def forget_models(self, doc: DrawingDocument,
                      base_dir: Optional[str] = None) -> None:
        """Load every model again, here and in the workers, the next
        time a view asks.  For Update: a part placed in an assembly can
        change while the assembly's own file does not, and the bodies
        are kept by that file."""
        base = base_dir if base_dir is not None else doc.base_dir
        held = getattr(self, "_signatures", None)
        if held is None:
            held = self._signatures = {}
        changed = False
        for path in self._model_paths(doc, base):
            now = self._signature(path)
            key = os.path.normcase(os.path.abspath(path))
            if held.get(key) != now:
                held[key] = now
                changed = True
        if not changed and held:
            # nothing it is made of has moved: the bodies and the lines
            # worked out from them are still the truth
            return
        self.library.forget()
        self._warmed = {}
        self.warm(doc, base_dir, fresh=True)

    def gone(self, doc: DrawingDocument,
             base_dir: Optional[str] = None) -> List[str]:
        """The files the views were drawn from that are not there now:
        drawn again, their lines would go."""
        base = base_dir if base_dir is not None else doc.base_dir
        out: List[str] = []
        for path in self._model_paths(doc, base):
            known = doc.hashes.get(files_key(path, base), "")
            for name in files_since(known, files_now(path))[1]:
                if name not in out:
                    out.append(name)
        for sheet in doc.live_sheets():
            for view in sheet.views:
                if view.kind == BASE and view.ref.path \
                        and view.projection is not None \
                        and not (view.ref.resolve(base) if base
                                 else os.path.exists(view.ref.path)):
                    name = view.ref.name or os.path.basename(view.ref.path)
                    if name not in out:
                        out.append(name)
        return out

    def level(self, doc: DrawingDocument, unsaved=(),
              base_dir: Optional[str] = None) -> None:
        """What every view shows is what the files hold now: a part drawn
        while it was changed in its tab, and saved since, has another file
        but no other shape.  Only for the caller that knows it is so.
        ``unsaved`` are the files whose tabs hold something else yet."""
        base = base_dir if base_dir is not None else doc.base_dir
        for path in self._model_paths(doc, base):
            key = os.path.normcase(os.path.abspath(path))
            if key in doc.hashes:
                doc.hashes[key] = _held_by(path, unsaved)
            key = files_key(path, base)
            if doc.hashes.get(key, "").startswith("["):
                doc.hashes[key] = json.dumps(files_now(path, unsaved))

    def _model_paths(self, doc: DrawingDocument, base: str) -> List[str]:
        out = []
        for sheet in doc.live_sheets():
            for view in sheet.views:
                if view.kind != BASE or not view.ref.path:
                    continue
                path = view.ref.resolve(base) if base else None
                if path and os.path.exists(path) and path not in out:
                    out.append(path)
        return out

    def _signature(self, path: str) -> Tuple:
        """What a model is made of as it stands: every file in it with
        its time, and any of them open in a tab with the body the tab
        has published."""
        files = [path]
        try:
            if fileformat.is_assembly(path):
                from .parts import leaf_parts
                files += leaf_parts(path)
                files += _subassemblies(path)
        except Exception:
            pass
        provider = getattr(self.library, "provider", None)
        out = []
        for name in sorted(set(os.path.normcase(os.path.abspath(f))
                               for f in files)):
            try:
                stamp = os.path.getmtime(name)
            except OSError:
                stamp = None
            live = 0
            if provider is not None:
                try:
                    shape = provider(name)
                    live = id(shape) if shape is not None else 0
                except Exception:
                    live = 0
            out.append((name, stamp, live))
        return tuple(out)

    def warm(self, doc: DrawingDocument,
             base_dir: Optional[str] = None, fresh: bool = False) -> int:
        """Have every worker load the models this drawing is drawn from,
        once per model as it is on disk, so the next view placed or
        updated does not start by loading them.  How many were sent."""
        from . import rules, workers

        helpers = workers.pool()
        if helpers is None:
            return 0
        base = base_dir if base_dir is not None else doc.base_dir
        sent = getattr(self, "_warmed", None)
        if sent is None:
            sent = self._warmed = {}
        count = 0
        trusted = None
        for sheet in doc.live_sheets():
            for view in sheet.views:
                if view.kind != BASE or not view.ref.path:
                    continue
                path = view.ref.resolve(base) if base else None
                if not path or not os.path.exists(path):
                    continue
                key = os.path.normcase(os.path.abspath(path))
                try:
                    stamp = os.path.getmtime(path)
                except OSError:
                    continue
                if sent.get(key) == stamp:
                    continue
                sent[key] = stamp
                if trusted is None:
                    trusted = sorted(rules.trusted_paths())
                helpers.broadcast("hold", path=os.path.abspath(path),
                                  trusted=trusted, fresh=fresh)
                count += 1
        return count

    def exact_jobs(self, doc: DrawingDocument,
                   base_dir: Optional[str] = None) -> Dict:
        """The real lines of every draft view, asked of the workers; the
        futures, keyed for rebuild(handed=...).  Empty without workers."""
        base = base_dir if base_dir is not None else doc.base_dir
        return self._hand_out(doc, base, False, drafts=True)

    # -- after a view is moved --------------------------------------------

    def _drawn_direction(self, doc: DrawingDocument, sheet: Sheet,
                         view: View):
        """Which way a view looks, to remember it was drawn that way."""
        if view.kind in (SECTION, DETAIL):
            return None
        try:
            return self._plain_direction(doc, sheet, view)
        except Exception:
            return None

    def turned(self, doc: DrawingDocument, sheet: Sheet) -> List[View]:
        """The views that now look a different way from how they are drawn.

        A projected view looks whichever way it sits from its parent, so
        dragging one across to the other side turns it.  Nearly every move
        turns nothing: a view slid along its line, or a parent dragged with
        its projections, looks the way it did, and has nothing to redraw.
        Whatever comes from a turned view turns with it.
        """
        out: List[View] = []
        for view in self._in_order(sheet):
            if view.parent and any(v.id == view.parent for v in out):
                out.append(view)
                continue
            drawn = getattr(view, "drawn_as", None)
            if view.kind != PROJECTED or view.projection is None \
                or drawn is None:
                continue
            now = self._drawn_direction(doc, sheet, view)
            if now is None:
                continue
            if any(abs(a - b) > 1e-9 for pair in zip(now, drawn)
                   for a, b in zip(pair[0], pair[1])):
                out.append(view)
        return out

    def redraw(self, doc: DrawingDocument, sheet: Sheet,
               views: Sequence[View],
               base_dir: Optional[str] = None) -> DrawingReport:
        """Draw these views again, and only these."""
        report = DrawingReport()
        was = dict(doc.hashes)
        base = base_dir if base_dir is not None else doc.base_dir
        wanted = {id(v) for v in views}
        models: Dict[int, Tuple[Optional[TopoDS_Shape], object, str]] = {}
        for view in self._in_order(sheet):
            if id(view) not in wanted:
                continue
            self._one(doc, sheet, view, base, models, report, True)
            if view.projection is not None:
                self._settle(doc, sheet, view, view.projection)
                view.drawn_as = self._drawn_direction(doc, sheet, view)
        if any((v.stale or getattr(v, "may_be_old", False))
               and id(v) not in wanted
               for s in doc.live_sheets() for v in s.views):
            # the others still show what the model was
            doc.hashes = was
        self._reanchor(doc, sheet, models, report)
        report.ok = not report.missing and not report.errors
        return report

    def _reanchor(self, doc: DrawingDocument, sheet: Sheet, models: Dict,
                  report: DrawingReport) -> None:
        """Put every anchored dimension back where its geometry now is.

        A dimension that was snapped to model vertices is a statement about
        the part, not about the paper: make the part longer and the
        dimension should grow with it and go on reading the truth.  One that
        can no longer find what it was attached to is marked sick and left
        on the sheet, because silently deleting somebody's dimension is a
        far worse answer than showing it in red.
        """
        holes: Dict[int, List] = {}
        for note in sheet.annotations:
            if not note.anchored and not any(note.follow):
                continue
            view = sheet.view(note.view)
            if view is None:
                note.sick = True
                continue
            origin = doc.view_model(sheet, view)
            entry = models.get(origin.id) if origin is not None else None
            if view.projection is None:
                continue
            if entry is None or entry[0] is None:
                # nothing was reloaded this pass, so there is nothing new to
                # say; leave the dimension exactly as it was
                if not note.anchored:
                    note.points = self._followed(note, view, note.points)
                continue

            shape = entry[0]
            scale = doc.view_scale(sheet, view)
            frame = hlr.camera(*self._resolved_orientation(doc, sheet, view))
            middle = view.projection.centre

            first = note.anchors[0] if note.anchors else None
            if note.kind in (drawing.RADIUS, drawing.DIAMETER) \
                    and first is not None and first.kind == "edge":
                # a circle's centre and size, read off the model again;
                # the label stays the same way round from it
                found = first.rebind(shape)
                circle = _circle_of(found) if found is not None else None
                if circle is None or not first.resolved:
                    if not note.sick:
                        report.errors.append(
                            "%s: the circle it measured is gone"
                            % (note.text or note.kind))
                    note.sick = True
                    continue
                where, r = circle
                cx, cy = hlr.to_paper(where, frame, middle)
                cx, cy, r = cx * scale, cy * scale, r * scale
                old = note.points
                dx, dy = ((old[1][0] - old[0][0], old[1][1] - old[0][1])
                          if len(old) >= 2 else (1.0, 0.0))
                length = math.hypot(dx, dy) or 1.0
                note.points = [[cx, cy], [cx + dx / length * r,
                                          cy + dy / length * r]]
                note.sick = False
                if note.read and note.read == "n" + note.prefix:
                    direction, up = self._resolved_orientation(doc, sheet,
                                                               view)
                    note.prefix = counted(round_features(
                        shape, direction, up, middle, scale), r)
                    note.read = "n" + note.prefix
                continue

            moved, lost, centre = [], False, None
            for index, ref in enumerate(note.anchors):
                if ref is None:
                    moved.append(note.points[index]
                                 if index < len(note.points) else [0.0, 0.0])
                    continue
                found = ref.rebind(shape)
                if found is None or not ref.resolved:
                    lost = True
                    break
                # a circle's edge stands for its centre, whole or not
                circle = _circle_of(found) if ref.kind == "edge" else None
                x, y = hlr.to_paper(circle[0] if circle is not None
                                    else kernel.shape_centre(found),
                                    frame, middle)
                x, y = x * scale, y * scale
                if circle is not None:
                    centre = centre or (x, y)
                    word = (note.follow[index] if index < len(note.follow)
                            else "")
                    if word.startswith("rim:"):
                        way = math.radians(float(word[4:]))
                        x += circle[1] * scale * math.cos(way)
                        y += circle[1] * scale * math.sin(way)
                moved.append([x, y])

            if lost:
                if not note.sick:
                    report.errors.append(
                        "%s: what it measured is no longer on the model"
                        % (note.text or note.kind))
                note.sick = True
                continue
            note.sick = False
            moved += [list(p) for p in note.points[len(moved):]]
            if note.kind == drawing.CENTRELINE and len(moved) >= 2:
                # tied where it starts and ends, drawn a little past
                moved[:2] = run_past(moved[0], moved[1], note.value)
            note.points = self._followed(note, view, moved)
            if note.kind == drawing.LEADER and centre is not None \
                    and note.read and note.text == note.read:
                if view.id not in holes:
                    holes[view.id] = spots = []
                    direction, up = self._resolved_orientation(doc, sheet,
                                                               view)
                    hole_notes(shape, direction, up, middle, scale,
                               centres_out=spots,
                               threads=self.threads_of(doc, sheet, view))
                for spot, label in holes[view.id]:
                    if math.dist(spot, centre) <= 0.05:
                        note.text = note.read = label
                        break

    @staticmethod
    def _followed(note, view: View, points) -> List[List[float]]:
        """An annotation's points, those that follow the view's outline
        put where the outline now is."""
        box = view.projection.box
        edge = {"x0": box[0], "y0": box[1], "x1": box[2], "y1": box[3]}
        out = [list(p) for p in points]
        for index, word in enumerate(note.follow[:len(out)]):
            for part in word.split(","):
                if part in edge:
                    out[index][0 if part[0] == "x" else 1] = edge[part]
        return out

    @staticmethod
    def _turned_under(sheet: Sheet, view: View) -> None:
        """A view now looks another way.  What is tied to the model goes
        with it (_reanchor), as in Inventor; a dimension or a centre line
        that only lies on the paper is about a side no longer there, and
        is shown so.  The automated centre marks are for the window to put
        on again."""
        view.looks_new = True
        for note in sheet.annotations:
            if note.view == view.id and not note.anchored \
                    and note.kind in TURNED_LOOSE \
                    and note.text != drawing.AUTO_CENTRES:
                note.sick = True

    def _settle(self, doc: DrawingDocument, sheet: Sheet, view: View,
                projection: hlr.Projection) -> bool:
        """Keep what is drawn on a view on the same place of the part.

        A view is centred on the middle of the part, and everything on it,
        a section's line, a detail's circle, a dimension's ends, is kept
        from that middle.  A part made longer at one end has its middle
        somewhere else, and all of it slid off what it was drawn on.
        True when anything moved.
        """
        if view.kind == DETAIL:
            return False                # it is centred on its own circle
        try:
            direction, up = self._resolved_orientation(doc, sheet, view)
        except Exception:
            return False
        if view.kind == SECTION and len(view.cut) >= 4:
            # what a section shows also turns on its line
            line = _unit([view.cut[2] - view.cut[0],
                          view.cut[3] - view.cut[1], 0.0])
            direction = tuple(direction) + (line[0], line[1])
        now = [float(c) for c in (*projection.centre, *direction, *up)]
        was, view.middle = view.middle, now
        if len(was) >= 8 and any(abs(a - b) > 1e-6 for a, b in zip(
                (*was[2:5], *was[-3:]), (*direction[:3], *up))):
            self._turned_under(sheet, view)
        if len(was) != len(now) or any(
                abs(a - b) > 1e-6 for a, b in zip(was[2:], now[2:])):
            return False
        scale = doc.view_scale(sheet, view) or 1.0
        dx, dy = (was[0] - now[0]) * scale, (was[1] - now[1]) * scale
        if math.hypot(dx, dy) < 1e-6:
            return False

        def shift(points):
            return [[p[0] + dx, p[1] + dy, *p[2:]] for p in points]
        for note in sheet.annotations:
            # words beside the view stay beside it
            if note.view == view.id and note.kind not in (
                    drawing.NOTE, drawing.TOOL):
                note.points = shift(note.points)
        for child in sheet.views:
            if child.parent != view.id:
                continue
            if child.kind == SECTION and len(child.cut) >= 4:
                child.cut = [child.cut[0] + dx, child.cut[1] + dy,
                             child.cut[2] + dx, child.cut[3] + dy]
            elif child.kind == DETAIL and len(child.centre) >= 2:
                child.centre = [child.centre[0] + dx, child.centre[1] + dy]
        for table in sheet.parts_lists:
            if table.kind == "holes" and table.view == view.id \
                    and not table.datum_corner:
                table.datum = [table.datum[0] + dx, table.datum[1] + dy]
        if len(view.crop) >= 4:
            view.crop = [view.crop[0] + dx, view.crop[1] + dy,
                         view.crop[2] + dx, view.crop[3] + dy]
        view.breakout = shift(view.breakout)
        view.breaks = [[b[0], b[1] + (dy if b[0] else dx),
                        b[2] + (dy if b[0] else dx), *b[3:]]
                       for b in view.breaks]
        return True

    def _recount(self, doc: DrawingDocument, sheet: Sheet, base: str,
                 models: Dict, report: DrawingReport) -> None:
        """Read the assembly again, so a parts list is never out of date.

        The rows are not stored in the file as truth, only as the last thing
        seen: the assembly is what a parts list is about, and if somebody
        adds a bracket upstairs the list should say so without being asked.
        A drawing opened away from its models keeps the old rows, which is
        the whole reason they are written out at all.
        """
        for table in sheet.parts_lists:
            if table.kind == drawing.TABLE:
                continue            # what was typed into it stands
            view = sheet.view(table.view) or sheet.base_view()
            if view is None:
                table.error = "it has no view to list"
                continue
            if table.kind == "holes":
                self._hole_rows(doc, sheet, view, table, base, models)
                continue
            origin = doc.view_model(sheet, view)
            entry = models.get(origin.id) if origin is not None else None
            if entry is None and not table.rows:
                # nothing was reloaded this pass and the table has never
                # been filled, so go and get the model just for it
                entry = self._load_for(doc, origin, base)
            if entry is None or entry[1] is None:
                if not table.rows:
                    table.error = "its model is not loaded"
                continue
            folder = os.path.dirname(os.path.abspath(entry[2]))
            try:
                table.rows = bom.rows_for(entry[1], folder, self.library,
                                          table.recurse,
                                          mass="mass" in table.columns)
                table.arrange()
                table.error = ""
            except Exception as exc:
                table.error = str(exc)
                report.errors.append("parts list: %s" % exc)

        # Write each balloon's number onto the balloon.  The sheet asks the
        # parts list every time it is painted, but the tree and anything
        # else holding only the annotation cannot, and a balloon that reads
        # one number on the paper and another in the browser is worse than
        # useless.
        for note in sheet.annotations:
            if note.kind == drawing.BALLOON and note.component:
                found = doc.balloon_number(sheet, note)
                note.sick = found == 0
                note.item = found

    def _hole_rows(self, doc: DrawingDocument, sheet: Sheet, view: View,
                   table, base: str, models: Dict) -> None:
        """Inventor's Hole Table: every hole the view sees end on, a tag
        each, A1, A2 for the first size, B1 for the next, with where it
        is from the table's datum in model millimetres and its note."""
        origin = doc.view_model(sheet, view)
        entry = models.get(origin.id) if origin is not None else None
        if entry is None:
            if table.rows:
                return              # nothing reloaded: the rows stand
            entry = self._load_for(doc, origin, base)
        if entry is None or entry[0] is None or view.projection is None:
            if not table.rows:
                table.error = "its model is not loaded"
            return
        try:
            direction, up = self._resolved_orientation(doc, sheet, view)
        except Exception:
            return
        scale = doc.view_scale(sheet, view) or 1.0
        spots: List = []
        hole_notes(entry[0], direction, up, view.projection.centre, scale,
                   centres_out=spots, infer_fasteners=table.infer_fasteners,
                   threads=self.threads_of(doc, sheet, view, base))
        groups: Dict[str, List] = {}
        for spot, label in spots:
            words = re.sub(r"^\d+x ", "", label)
            groups.setdefault(words, []).append(spot)
        if table.datum_corner:
            table.datum = [float(c) for c in view.projection.box[:2]]
        dx, dy = table.datum[0], table.datum[1]
        rows = []
        for letter, (words, places) in zip(
                "ABCDEFGHJKLMNPRSTUVWXYZ", groups.items()):
            places.sort(key=lambda p: (-round(p[1], 3), round(p[0], 3)))
            # the hole's size on the paper, for its tag to stand clear
            size = hole_size(words)
            for number, (x, y) in enumerate(places, 1):
                rows.append(bom.Row(
                    item=len(rows) + 1, quantity=1,
                    extra={"HOLE": "%s%d" % (letter, number),
                           "XDIM": _mm((x - dx) / scale + 0.0),
                           "YDIM": _mm((y - dy) / scale + 0.0),
                           "DESCRIPTION": words,
                           "_x": "%.6f" % x, "_y": "%.6f" % y,
                           "_r": "%.6f" % (size / 2.0 * scale)}))
        table.rows = rows
        table.error = "" if rows else "no hole is seen end on in %s"             % view.label

    def _load_for(self, doc: DrawingDocument, origin: Optional[View],
                  base: str):
        """The (shape, document, path) behind a base view, loaded on demand."""
        if origin is None or not origin.ref.path:
            return None
        path = origin.ref.resolve(base) if base else None
        if path is None or not os.path.exists(path):
            return None
        try:
            return load_model(path, self.library) + (path,)
        except Exception:
            return None

    def balloon_targets(self, doc: DrawingDocument, sheet: Sheet, view: View,
                        base_dir: Optional[str] = None
                        ) -> List[Tuple[str, Tuple[float, float], List]]:
        """Where each component of a view's assembly sits on the paper.

        Gives back one (file, middle, corners) triple per placed component.
        The middle is a fallback; the corners are that component's own
        vertices projected onto the paper, and a balloon should land on
        whichever of them is nearest the bubble.  A leader that points at
        the middle of a part is pointing at a spot buried inside the
        assembly, which on an isometric means the arrow crosses everything
        else to get there.
        """
        origin = doc.view_model(sheet, view)
        if origin is None or not origin.ref.path:
            return []
        folder = base_dir if base_dir is not None else doc.base_dir
        path = origin.ref.resolve(folder) if folder else None
        if path is None or not os.path.exists(path):
            return []
        try:
            from .assembly import AssemblyDocument

            if fileformat.peek(path).type != fileformat.ASSEMBLY:
                return []
            document = AssemblyDocument.load(path)
            document.library = self.library
            document.rebuild()
        except Exception:
            return []
        occurrences = getattr(document, "occurrences", None)
        if not occurrences:
            return []

        scale = doc.view_scale(sheet, view)
        middle = view.projection.centre if view.projection else (0.0, 0.0)
        frame = hlr.camera(*self._resolved_orientation(doc, sheet, view))
        inner = os.path.dirname(os.path.abspath(path))

        # every place a part is used, for the balloon to go to the one that
        # can be seen: the first of eight bolts may be behind a plate
        held: Dict[str, List] = {}
        for occurrence in occurrences:
            if occurrence.suppressed or not occurrence.visible \
                    or occurrence.weld:
                continue        # a weld bead is on no list, so has no number
            placed = occurrence.placed()
            if placed is None:
                continue
            key = bom.key_for(occurrence.ref.resolve(inner) or "")
            held.setdefault(key, []).append((occurrence, placed))

        out: List[Tuple[str, Tuple[float, float], List]] = []
        self.out_of_sight = []
        spots = None
        if view.kind != DETAIL and not getattr(origin, "exploded", ""):
            try:
                spots = self._in_sight(
                    doc, sheet, view,
                    [placed for places in held.values()
                     for _o, placed in places], frame, middle, scale)
            except Exception:
                spots = None
        count = 0
        for places in held.values():
            mine = (spots[count:count + len(places)] if spots is not None
                    else [None] * len(places))
            count += len(places)
            # the first of them that shows about as much as any does
            most = max((len(m[0]) for m in mine if m is not None), default=0)
            pick = next((i for i, m in enumerate(mine)
                         if m is not None and most
                         and len(m[0]) >= 0.6 * most), 0)
            occurrence, placed = places[pick]
            try:
                centre = kernel.shape_centre(placed)
            except Exception:
                continue
            x, y = hlr.to_paper(centre, frame, middle)
            corners = []
            try:
                for vertex in kernel.vertices(placed):
                    vx, vy = hlr.to_paper(kernel.shape_centre(vertex), frame,
                                          middle)
                    corners.append((vx * scale, vy * scale))
            except Exception:
                corners = []
            name = occurrence.ref.resolve(inner) or occurrence.ref.path
            centre = (x * scale, y * scale)
            if mine[pick] is not None:
                seen, shows = mine[pick]
                if not len(seen):
                    self.out_of_sight.append(name)
                else:
                    if not shows(centre):
                        near = min(seen, key=lambda p: math.dist(p, centre))
                        centre = (float(near[0]), float(near[1]))
                    # its corners that can be seen, or else places on it
                    corners = [c for c in corners if shows(c)] or [
                        (float(p[0]), float(p[1]))
                        for p in seen[::max(1, len(seen) // 60)]]
            out.append((name, centre, corners))
        return out

    def _in_sight(self, doc: DrawingDocument, sheet: Sheet, view: View,
                  shapes: Sequence, frame, middle, scale: float) -> List:
        """What of each shape a view shows: places on the paper where it is
        the nearest thing, and whether a given place is one of them."""
        import numpy as np

        from .cam3d import triangles
        from .raster import Buffer
        nets = self.__dict__.setdefault("_nets", {})
        way = [np.array([v.X(), v.Y(), v.Z()]) for v in
               (frame.XDirection(), frame.YDirection(), frame.Direction())]
        o = frame.Location()
        origin = np.array([o.X(), o.Y(), o.Z()])
        clip = None
        if view.kind == SECTION and len(view.cut) >= 4:
            parent = sheet.view(view.parent)
            shape = self.model_of(doc, sheet, view)
            point, normal = self._cut_plane(doc, sheet, view, parent,
                                            shape)[:2]
            clip = (np.array(point), np.array(normal))
        flat = []
        for shape in shapes:
            where = shape.Location()
            plain = shape.Located(TopLoc_Location())
            key = plain.TShape()
            net = next((n for t, n in nets.get(hash(key), ())
                        if t.IsSame(plain)), None)
            if net is None:
                box = kernel.bounding_box(plain)
                size = max(box[3] - box[0], box[4] - box[1],
                           box[5] - box[2], 1e-3)
                try:
                    net = triangles(plain, size / 150.0, 0.6)
                except ValueError:
                    net = np.zeros((0, 3, 3))
                nets.setdefault(hash(key), []).append((plain, net))
            t = where.Transformation()
            turn = np.array([[t.Value(r, c) for c in (1, 2, 3)]
                             for r in (1, 2, 3)])
            move = np.array([t.Value(r, 4) for r in (1, 2, 3)])
            real = net.reshape(-1, 3) @ turn.T + move
            rel = real - origin
            flat.append((np.column_stack((
                (rel @ way[0] - middle[0]) * scale,
                (rel @ way[1] - middle[1]) * scale, rel @ way[2])),
                None if clip is None else (real - clip[0]) @ clip[1]))
        every = np.concatenate([p for p, _c in flat])
        if not len(every):
            return [([], lambda _p: False) for _s in shapes]
        low, high = every[:, :2].min(axis=0), every[:, :2].max(axis=0)
        per = 1000.0 / max(*(high - low), 1e-6)
        wide = int(math.ceil((high[0] - low[0]) * per)) + 1
        tall = int(math.ceil((high[1] - low[1]) * per)) + 1
        buffer = Buffer(wide, tall)
        for who, (points, past) in enumerate(flat):
            if not len(points):
                continue
            xyz = points.copy()
            xyz[:, 0] = (xyz[:, 0] - low[0]) * per
            xyz[:, 1] = (high[1] - xyz[:, 1]) * per
            buffer.draw(xyz, np.zeros_like(xyz),
                        np.arange(len(xyz)).reshape(-1, 3), who, clip=past)
        image = buffer.who.reshape(tall, wide)
        out = []
        for who in range(len(shapes)):
            rows, columns = np.nonzero(image == who)
            seen = np.column_stack((low[0] + (columns + 0.5) / per,
                                    high[1] - (rows + 0.5) / per))

            def shows(p, who=who):
                c = int((p[0] - low[0]) * per)
                r = int((high[1] - p[1]) * per)
                return bool((image[max(0, r - 1):r + 2,
                                   max(0, c - 1):c + 2] == who).any())
            out.append((seen, shows))
        return out

    def model_of(self, doc: DrawingDocument, sheet: Sheet, view: View,
                 base_dir: Optional[str] = None):
        """The body a view is drawn from, for snapping and measuring."""
        origin = doc.view_model(sheet, view)
        if origin is None or not origin.ref.path:
            return None
        base = base_dir if base_dir is not None else doc.base_dir
        path = origin.ref.resolve(base) if base else None
        if path is None or not os.path.exists(path):
            return None
        try:
            shape = self.library.shape(path)
        except Exception:
            return None
        if getattr(origin, "exploded", "") and shape is not None:
            # pulled apart: snapping and measuring use what is drawn
            try:
                from .assembly import AssemblyDocument
                stamp = drawing.file_hash(path)
                key = (os.path.normcase(os.path.abspath(path)), stamp,
                       origin.exploded, origin.step)
                held = getattr(self, "_explosions", {}).get(key)
                if held is not None:
                    return held[0]
                return self._exploded(origin, AssemblyDocument.load(path),
                                      path, stamp)
            except Exception:
                return shape
        return shape

    def threads_of(self, doc: DrawingDocument, sheet: Sheet, view: View,
                   base_dir: Optional[str] = None) -> List:
        """The threaded bores of a view's part, for its hole notes; none
        for an assembly's."""
        from . import threads
        origin = doc.view_model(sheet, view)
        if origin is None or not origin.ref.path:
            return []
        base = base_dir if base_dir is not None else doc.base_dir
        path = origin.ref.resolve(base) if base else None
        try:
            if path is None or \
                    fileformat.peek(path).type == fileformat.ASSEMBLY:
                return []
            at = os.stat(path)
            key = (os.path.normcase(os.path.abspath(path)), at.st_mtime_ns,
                   at.st_size, bool(origin.flat or view.flat))
            held = self.__dict__.setdefault("_callouts", {})
            if key not in held:
                from .document import Document
                held[key] = threads.callouts_of(Document.load(path),
                                                by_size=key[3])
            return held[key]
        except Exception:                               # noqa: BLE001
            return []

    @staticmethod
    def _in_order(sheet: Sheet) -> List[View]:
        """Views with every parent ahead of its children."""
        done: List[View] = []
        placed = set()
        remaining = list(sheet.views)
        while remaining:
            progressed = False
            for view in list(remaining):
                if view.parent and view.parent not in placed:
                    continue
                done.append(view)
                placed.add(view.id)
                remaining.remove(view)
                progressed = True
            if not progressed:          # a cycle; take what is left as it is
                done.extend(remaining)
                break
        return done

    def _one(self, doc: DrawingDocument, sheet: Sheet, view: View,
             base: str, models: Dict, report: DrawingReport,
             force: bool) -> None:
        view.error = ""
        view.stale = False
        view.may_be_old = False

        origin = doc.view_model(sheet, view)
        if origin is None or not origin.ref.path:
            view.error = "no model"
            report.errors.append("%s has no model" % view.label)
            return

        path = origin.ref.resolve(base) if base else (
            origin.ref.path if os.path.isabs(origin.ref.path) else None)
        if path is None or not os.path.exists(path):
            view.error = "cannot find %s" % (origin.ref.name
                                             or origin.ref.path)
            report.missing.append(view.label)
            return

        # has the model changed since this view was generated?
        stamp = drawing.file_hash(path)
        key = os.path.normcase(os.path.abspath(path))
        known = doc.hashes.get(key)
        changed = known is not None and known != stamp
        held = getattr(self, "_files", None)
        made_of = held.get(key) if held is not None else None
        if made_of is None:
            made_of = files_now(path)
            if held is not None:
                held[key] = made_of
        parts_key = files_key(path, base)
        behind, lost = files_since(doc.hashes.get(parts_key, ""), made_of)
        if changed and not behind:
            behind = [os.path.basename(path)]
        changed = changed or bool(behind)
        if not changed and not force and view.projection is not None:
            when = _age(doc, doc.hashes.get(parts_key, ""))
            later = written_after(path, when) if when is not None else []
            if known == stamp and os.path.basename(path) in later:
                later.remove(os.path.basename(path))    # the same as ever
            later += [n for n in lost if n not in later]
            if later:
                view.may_be_old = True
                self._old_models.add(key)
                report.maybe += [n for n in later if n not in report.maybe]
                report.lost += [n for n in lost if n not in report.lost]

        if view.projection is not None and not force and not changed:
            report.cached += 1
            return
        if changed and not force:
            view.stale = True
            report.stale.append(view.label)
            self._old_models.add(key)
            report.behind += [n for n in behind if n not in report.behind]
            report.lost += [n for n in lost if n not in report.lost]
            if view.projection is not None:
                return

        if origin.id not in models:
            models[origin.id] = load_model(path, self.library) + (path,)
            # what it was made of when loaded, for Update to compare with
            held = getattr(self, "_signatures", None)
            if held is None:
                held = self._signatures = {}
            mark = os.path.normcase(os.path.abspath(path))
            if mark not in held:
                try:
                    held[mark] = self._signature(path)
                except Exception:
                    pass
        shape, document, _p = models[origin.id]
        if getattr(origin, "exploded", "") and shape is not None:
            try:
                shape = self._exploded(origin, document, path, stamp)
            except Exception as exc:
                view.error = "cannot explode it: %s" % exc
                report.errors.append("%s: %s" % (view.label, view.error))
                return
        if shape is None:
            view.error = "%s has no body to draw" % os.path.basename(path)
            report.errors.append(view.error)
            return
        self._shape_now = shape
        self._path_now = os.path.normcase(os.path.abspath(path))

        try:
            if view.flat and view.kind == BASE:
                projection = self._flat(doc, sheet, view, document)
            else:
                projection = self._project(doc, sheet, view, shape)
        except Exception as exc:
            view.error = str(exc)
            report.errors.append("%s: %s" % (view.label, exc))
            return

        if not projection.ok:
            view.error = projection.error
            report.errors.append("%s: %s" % (view.label, projection.error))
            return

        if self._settle(doc, sheet, view, projection) and view.breakout:
            # what was opened up was worked out before it was moved
            projection = self._project(doc, sheet, view, shape)
        self._add_threads(doc, sheet, view, document, projection, shape)
        self._add_fills(doc, sheet, view, shape, projection, document, path)
        self._add_trails(doc, sheet, view, origin, projection)
        self._add_overlays(doc, sheet, view, origin, path, projection)
        if len(view.crop) >= 4:
            cropped = cropped_projection(projection, view.crop)
            if cropped is None:
                view.error = "nothing of it is inside the crop"
                report.errors.append("%s: %s" % (view.label, view.error))
                return
            projection = cropped
        if projection.of_kind(hlr.CUT):
            projection.hatch = view.hatch_pattern or drawing.hatch_for_material(
                getattr(document, "material", "")) or "steel"
        view.projection = projection
        if key not in getattr(self, "_old_models", ()):
            # with other views still showing what it was, the drawing is
            # behind until they are drawn too
            doc.hashes[key] = stamp
            doc.hashes[parts_key] = json.dumps(made_of)
        report.generated += 1

    def _add_threads(self, doc: DrawingDocument, sheet: Sheet, view: View,
                     document, projection: hlr.Projection,
                     shape=None) -> None:
        """A part's cosmetic threads, drawn on its plain views as ISO
        6410 has them.  Not on an assembly's views, where another part
        may stand in front of them, nor on sections and details: a detail
        takes them from its parent with the rest of its lines."""
        if view.kind in (SECTION, DETAIL) or view.flat or view.breakout:
            return
        if document is None or getattr(document, "occurrences", None)                 is not None:
            return
        from . import threads
        try:
            marks = threads.marks_of(document)
        except Exception:
            marks = []
        if not marks:
            return
        try:
            direction, up = self._plain_direction(doc, sheet, view)
        except Exception:
            return
        scale = doc.view_scale(sheet, view) or 1.0
        hidden = doc.view_display(sheet, view) == WITH_HIDDEN
        lines = hlr.thread_lines(marks, direction, up, projection.centre,
                                 hidden=hidden, shape=shape)
        for line in lines:
            line.points = [(x * scale, y * scale) for x, y in line.points]
        projection.lines.extend(lines)

    def _add_overlays(self, doc: DrawingDocument, sheet: Sheet, view: View,
                      origin: Optional[View], path: str,
                      projection: hlr.Projection) -> None:
        """What moves of an assembly, drawn where it stands in its other
        positional representations: the open position of a lid over the
        closed one."""
        names = getattr(origin, "overlays", None) or []
        if not names or view.kind in (SECTION, DETAIL) or view.breakout \
                or getattr(origin, "exploded", ""):
            return
        try:
            direction, up = self._plain_direction(doc, sheet, view)
        except Exception:
            return
        scale = doc.view_scale(sheet, view) or 1.0
        for name in names:
            try:
                shape = self._positioned(path, name)
            except Exception as exc:
                view.error = "position %s: %s" % (name, exc)
                continue
            if shape is None:
                continue            # nothing stands anywhere else in it
            other = hlr.project(shape, direction, up, hidden=False,
                                tangents=False)
            if not other.ok:
                continue
            dx = other.centre[0] - projection.centre[0]
            dy = other.centre[1] - projection.centre[1]
            for line in other.lines:
                line.moved(dx, dy)
                line.scaled(scale)
                line.kind = hlr.OVERLAY
            projection.lines.extend(other.lines)
            xs = [p[0] for line in other.lines for p in line.points]
            ys = [p[1] for line in other.lines for p in line.points]
            box = projection.box
            projection.box = (min(box[0], *xs), min(box[1], *ys),
                              max(box[2], *xs), max(box[3], *ys))

    def _positioned(self, path: str, name: str):
        """The components of an assembly that stand somewhere else in one of
        its positions, there; None when none does."""
        from . import asmtools
        from .assembly import AssemblyDocument
        held = self.__dict__.setdefault("_positions", {})
        key = (os.path.normcase(os.path.abspath(path)),
               drawing.file_hash(path), name)
        if key not in held:
            document = AssemblyDocument.load(path)
            if name not in document.representations:
                raise ValueError("the assembly has none of that name")
            document.library = self.library
            folder = os.path.dirname(os.path.abspath(path))
            document.rebuild(folder)

            def stands():
                return {o.id: (o.placement.matrix().ravel().tolist()
                               + list(o.placement.position), o.model_state,
                               o.shape)
                        for o in document.occurrences
                        if o.visible and not o.suppressed
                        and o.shape is not None}
            before = stands()
            asmtools.activate(document, name)
            document.rebuild(folder)
            moved = []
            for oid, (pose, state, shape) in stands().items():
                was = before.get(oid)
                if was is None or state != was[1] or shape is not was[2] \
                        or any(abs(p - q) > 1e-6
                               for p, q in zip(pose, was[0])):
                    moved.append(document.occurrence(oid).placed())
            held[key] = kernel.compound(moved) if moved else None
        return held[key]

    def _exploded(self, origin: View, document, path: str, stamp):
        """The assembly pulled apart as the base view asks, kept so every
        view of it on the sheet draws the same body."""
        from . import explode
        if document is None or getattr(document, "occurrences", None) \
                is None:
            raise ValueError("only an assembly can be exploded")
        held = getattr(self, "_explosions", None)
        if held is None:
            held = self._explosions = {}
        key = (os.path.normcase(os.path.abspath(path)), stamp,
               origin.exploded, origin.step)
        found = held.get(key)
        if found is not None:
            return found[0]
        chosen = explode.find(document, origin.exploded)
        if chosen is None:
            raise ValueError("it has no exploded view called %s"
                             % origin.exploded)
        if not any(o.shape is not None for o in document.occurrences):
            document.library = self.library
            document.rebuild(os.path.dirname(os.path.abspath(path)))
        step = origin.step or None
        shape = explode.exploded_shape(document, chosen, step)
        centres = explode.centres(document)
        marks = chosen.trails_of(centres, step)
        try:
            turns = chosen.turns_of(centres, explode.sizes(document), step)
        except Exception:
            turns = []
        # a turn rides with the trails, marked as one: (oid, step, arc,
        # "turn")
        marks = list(marks) + [(oid, st, arc, "turn")
                               for oid, st, arc in turns]
        held[key] = (shape, marks, step)
        self._marks_now = marks
        return shape

    def _fill_colours(self, shape, document, path, view):
        """Read colours from the same occurrences used by an exploded view."""
        from . import explode

        def toned(body, ref):
            """A part's tones: one, or one for each of its solids."""
            solids = self.library.body_looks(ref)
            if solids is not None and solids.fit(body):
                return [(piece, _shade_tones(look.colour)) for piece, look
                        in zip(_pieces_of(body), solids)]
            return [(body, _shade_tones(self.library.appearance(ref).colour))]

        if getattr(document, "occurrences", None) is None:
            return toned(shape, path)
        if not any(o.shape is not None for o in document.occurrences):
            document.library = self.library
            document.rebuild()
        chosen = explode.find(document, view.exploded) if view.exploded else None
        placed = explode.placed_shapes(document, chosen, view.step or None)
        groups = []
        for occurrence in document.occurrences:
            body = placed.get(occurrence.id)
            ref = document.component_path(occurrence)
            if body is not None and ref:
                groups += toned(body, ref)
        return groups

    def _add_fills(self, doc: DrawingDocument, sheet: Sheet, view: View,
                   shape, projection: hlr.Projection, document, path) -> None:
        """A shaded view's flat tones under its lines."""
        projection.fills = []
        projection.fill_image = ""
        projection.fill_bounds = ()
        if doc.view_display(sheet, view) != drawing.SHADED:
            return
        if view.kind in (SECTION, DETAIL) or view.breakout or view.breaks:
            return
        try:
            direction, up = self._plain_direction(doc, sheet, view)
        except Exception:
            return
        held = getattr(self, "_fill_cache", None)
        if held is None:
            held = self._fill_cache = {}
        depth_test = bool(view.shade_palette) or view.fill_opacity != 1.0
        key = (id(shape), view.shade_palette, depth_test, path, tuple(round(c, 9) for c in direction),
               tuple(round(c, 9) for c in up),
               tuple(round(c, 6) for c in projection.centre))
        found = held.get(key)
        if found is None:
            try:
                colours = (self._fill_colours(shape, document, path, view)
                           if view.shade_palette else ())
                found = hlr.shade_fills(shape, direction, up,
                                        projection.centre, coloured_shapes=colours,
                                        depth_test=depth_test)
            except Exception:
                found = ("", ()) if depth_test else []
            held[key] = (shape, found)
        else:
            found = found[1]
        scale = doc.view_scale(sheet, view) or 1.0
        if depth_test:
            projection.fill_image, bounds = found
            projection.fill_bounds = tuple(float(v * scale) for v in bounds)
            return
        projection.fills = [(colour, [[(x * scale, y * scale)
                                       for x, y in tri] for tri in tris])
                            for colour, tris in found]

    def _add_trails(self, doc: DrawingDocument, sheet: Sheet, view: View,
                    origin: Optional[View], projection: hlr.Projection
                    ) -> None:
        """An exploded view's trails, dashed, and at a step the arrows
        showing which way each part goes on."""
        if origin is None or not getattr(origin, "exploded", ""):
            return
        if view.kind in (SECTION, DETAIL) or view.breakout:
            return
        held = getattr(self, "_explosions", {})
        found = None
        here = getattr(self, "_path_now", "")
        for key, value in held.items():
            if key[0] == here and key[2] == origin.exploded                     and key[3] == origin.step:
                found = value
        if found is None:
            return
        _shape, marks, step = found
        try:
            direction, up = self._plain_direction(doc, sheet, view)
        except Exception:
            return
        scale = doc.view_scale(sheet, view) or 1.0
        frame = hlr.camera(direction, up)

        def paper(p):
            x, y = hlr.to_paper(p, frame, projection.centre)
            return (x * scale, y * scale)

        for mark in marks:
            if len(mark) > 3 and mark[3] == "turn":
                # a turn: an arc round its axis, its head where it ends,
                # the way the part turns (#138)
                if not (step and getattr(origin, "arrows", True)):
                    continue
                points = [paper(p) for p in mark[2]]
                projection.lines.append(hlr.Polyline(points[:-1],
                                                     hlr.ARROW))
                a, b = points[-3], points[-1]
                span = math.dist(a, b) or 1.0
                ux, uy = (b[0] - a[0]) / span, (b[1] - a[1]) / span
                size = 2.6
                base = (b[0] - ux * size, b[1] - uy * size)
                left = (base[0] - uy * size * 0.45,
                        base[1] + ux * size * 0.45)
                right = (base[0] + uy * size * 0.45,
                         base[1] - ux * size * 0.45)
                projection.lines.append(hlr.Polyline(
                    [b, left, right, b], hlr.ARROWHEAD))
                continue
            _oid, _step, path = mark[:3]
            points = [paper(p) for p in path]
            projection.lines.append(hlr.Polyline(points, hlr.TRAIL))
            if not (step and getattr(origin, "arrows", True)):
                continue
            # along the trail, between the part and where it goes,
            # pointing the way it goes on
            a = points[-1]
            b = points[0]
            span = math.dist(a, b)
            if span < 4.0:
                continue
            tail = (a[0] + (b[0] - a[0]) * 0.25, a[1] + (b[1] - a[1]) * 0.25)
            head = (a[0] + (b[0] - a[0]) * 0.6, a[1] + (b[1] - a[1]) * 0.6)
            ux, uy = (b[0] - a[0]) / span, (b[1] - a[1]) / span
            size = min(3.5, span * 0.12)
            base = (head[0] - ux * size, head[1] - uy * size)
            left = (base[0] - uy * size * 0.45, base[1] + ux * size * 0.45)
            right = (base[0] + uy * size * 0.45, base[1] - ux * size * 0.45)
            projection.lines.append(hlr.Polyline([tail, base], hlr.ARROW))
            projection.lines.append(hlr.Polyline(
                [head, left, right, head], hlr.ARROWHEAD))

    @staticmethod
    def _tangents(doc: DrawingDocument, sheet: Sheet, view: View) -> bool:
        """Tangent edges as the base view a view comes from says."""
        base = doc.view_model(sheet, view)
        return getattr(base if base is not None else view, "tangents", True)

    def _flat(self, doc: DrawingDocument, sheet: Sheet, view: View,
              document) -> hlr.Projection:
        """A sheet metal part laid flat, seen from above, with its bend
        centre lines, as Inventor's flat pattern view is drawn."""
        from . import sheetmetal
        if document is None or getattr(document, "sheet_metal", None) is None:
            raise ValueError("the part is not sheet metal, so it has no "
                             "flat pattern")
        if getattr(document, "shape", None) is None:
            document.rebuild()
        flat = sheetmetal.flat_pattern(document)
        body = flat.solid if flat.solid is not None else flat.outline()
        direction, up = (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)
        projection = hlr.project(body, direction, up, hidden=False)
        if not projection.ok:
            return projection
        frame = hlr.camera(direction, up)
        top = max((p[2] for p in [kernel.bounding_box(body)[3:]]),
                  default=0.0)
        for a, b, _angle in flat.bends:
            projection.lines.append(hlr.Polyline(
                [hlr.to_paper((a[0], a[1], top), frame, projection.centre),
                 hlr.to_paper((b[0], b[1], top), frame, projection.centre)],
                hlr.BEND))
        return _scaled(projection, doc.view_scale(sheet, view))

    def _hand_out(self, doc: DrawingDocument, base: str,
                  force: bool, drafts: bool = False) -> Dict:
        """Send every plain view that needs drawing to the workers at once.

        Hidden line removal is the slow part of a drawing, a third of a
        second a view on the excavator, and every plain view of a sheet is
        independent of the others: each is the model seen from one way.
        So they are all worked out together, one per worker, while the
        sheet is put together here. Sections and details depend on the
        view they are cut from, so they stay here, after.
        """
        from . import rules, workers

        if self.draft and not drafts:
            # drafts are drawn here: quick enough, and only for a big model
            return {}
        helpers = workers.pool()
        if helpers is None:
            return {}
        jobs = []
        for sheet in doc.live_sheets():
            for view in self._in_order(sheet):
                if view.kind in (SECTION, DETAIL) or view.flat:
                    continue
                if drafts:
                    if not getattr(view, "draft", False):
                        continue
                elif view.projection is not None and not force:
                    continue
                origin = doc.view_model(sheet, view)
                if origin is None or not origin.ref.path:
                    continue
                if getattr(origin, "exploded", ""):
                    continue            # pulled apart here, not by a worker
                path = origin.ref.resolve(base) if base else (
                    origin.ref.path if os.path.isabs(origin.ref.path)
                    else None)
                if not path or not os.path.exists(path):
                    continue
                # A model open in a tab is drawn here, from the part as it
                # is in the tab: a worker reads the file, which does not
                # have what was changed since it was saved, and Update
                # showed the old part while opening the view showed the new
                if self._live_inside(path):
                    continue
                try:
                    direction, up = self._plain_direction(doc, sheet, view)
                except Exception:
                    continue
                held = self.library.peek(path)
                hidden = doc.view_display(sheet, view) == WITH_HIDDEN
                tangents = self._tangents(doc, sheet, view)
                if held is not None and self._known(projcache.plain_key(
                        id(held), direction, up, hidden, tangents)):
                    continue        # already worked out once
                if self._will_mend(path, direction, up, hidden, tangents):
                    continue        # drawn here, only where it changed
                jobs.append(((id(sheet), view.id), {
                    "path": os.path.abspath(path),
                    "direction": list(direction), "up": list(up),
                    "hidden": doc.view_display(sheet, view) == WITH_HIDDEN,
                    "tangents": self._tangents(doc, sheet, view)}))
        # one view is quicker drawn here than posted anywhere, and workers
        # not yet running cost more to start than a few views take; the
        # real lines behind a draft always go, the window is not waiting
        if not drafts and (len(jobs) < 2
                           or (helpers.running == 0 and len(jobs) < 4)):
            return {}
        trusted = sorted(rules.trusted_paths())
        return {key: helpers.submit("project", trusted=trusted, **args)
                for key, args in jobs}

    def _live_inside(self, path: str) -> bool:
        """Whether the model, or any part it places, is open in a tab:
        drawn here then, from the part as the tab has it, for a worker
        reads the file, which has not got the edit."""
        provider = getattr(self.library, "provider", None)
        if provider is None:
            return False
        try:
            if provider(path) is not None:
                return True
            if not fileformat.is_assembly(path):
                return False
            from .parts import leaf_parts
            return any(provider(leaf) is not None
                       for leaf in leaf_parts(path))
        except Exception:
            return False

    def _plain_direction(self, doc: DrawingDocument, sheet: Sheet,
                         view: View):
        """Which way a view that is not a section or a detail looks."""
        if view.kind == BASE:
            return orientation_of(view)
        if view.kind == PROJECTED:
            if view.direction:
                # an isometric told how to look, wherever it stands
                return orientation_of(view)
            parent = sheet.view(view.parent)
            if parent is None:
                raise ValueError("its parent view is gone")
            pd, pu = self._resolved_orientation(doc, sheet, parent)
            dx, dy = view.x - parent.x, view.y - parent.y
            if abs(dx) > 1e-6 and abs(dy) > 1e-6:
                return iso_orientation(pd, pu, dx, dy)
            return projected_orientation(pd, pu, dx, dy, doc.angle)
        if view.kind == AUXILIARY:
            parent = sheet.view(view.parent)
            if parent is None:
                raise ValueError("its parent view is gone")
            pd, pu = self._resolved_orientation(doc, sheet, parent)
            return auxiliary_orientation(pd, pu, view.radius)
        return orientation_of(view)

    def _will_mend(self, path, direction, up, hidden, tangents) -> bool:
        """Whether a view handed out would be better mended here: it was
        drawn before and little of its model has changed."""
        held = getattr(self, "_previous", {}) or {}
        probe = projcache.plain_key(0, direction, up, hidden, tangents)
        before = held.get((os.path.normcase(os.path.abspath(path)),)
                          + tuple(probe[2:6]))
        if before is None:
            return False
        try:
            shape = self.library.shape(path)
        except Exception:
            return False
        if shape is None or shape is before:
            return False
        if not projcache.shared().has((probe[0], id(before))
                                      + tuple(probe[2:])):
            return False
        try:
            return partial.plan(before, shape, direction, up) is not None
        except Exception:
            return False

    def _view_key(self, key) -> Tuple:
        """A plain view's key without the body: which model, seen how."""
        return (getattr(self, "_path_now", ""),) + tuple(key[2:6])

    def _remember(self, key, shape) -> None:
        """The body this view of this model was last drawn exactly from,
        for the next change to be drawn against."""
        held = getattr(self, "_previous", None)
        if held is None:
            held = self._previous = {}
        held[self._view_key(key)] = shape

    def _mended(self, key, shape, direction, up):
        """The view drawn again only round what changed since it was
        last drawn exactly (see partial), or None to draw it whole."""
        held = getattr(self, "_previous", {}) or {}
        before = held.get(self._view_key(key))
        if before is None or before is shape:
            return None
        cache = projcache.shared()
        old_key = (key[0], id(before)) + tuple(key[2:])
        old = cache.get(old_key, 1.0)
        if old is None:
            return None
        try:
            plan = partial.plan(before, shape, direction, up)
            if plan is None:
                return None
            region, involved = plan
            if region is None:
                mended = old            # nothing in it changed
            else:
                mended = partial.redraw(old, shape, region, involved,
                                        direction, up, key[4], key[5])
        except Exception:
            return None
        if mended is None:
            return None
        cache.put(key, mended, keep=shape)
        self._remember(key, shape)
        # a copy to hand out, the kept one stays as it is
        return cache.get(key, 1.0)

    @staticmethod
    def _known(key) -> bool:
        """Whether _kept would find the exact lines, without copying them."""
        cache = projcache.shared()
        if cache.has(key):
            return True
        return not key[4] and cache.has(key[:4] + (True,) + key[5:])

    @staticmethod
    def _kept(key, scale: float, allow_fast: bool = False):
        """(projection, is a draft) from the cache, or None.  The exact
        lines are best; with hidden lines off, the exact lines with them
        are as good; a draft does only when a draft was asked for."""
        cache = projcache.shared()
        found = cache.get(key, scale)
        if found is not None:
            return found, False
        hidden = key[4]
        if not hidden:
            withhidden = key[:4] + (True,) + key[5:]
            found = cache.get_without(withhidden, (hlr.HIDDEN,), scale)
            if found is not None:
                return found, False
        if allow_fast:
            draft = key[:-1] + (True,)
            found = cache.get(draft, scale)
            if found is not None:
                return found, True
        return None

    def _project(self, doc: DrawingDocument, sheet: Sheet, view: View,
                 shape: TopoDS_Shape) -> hlr.Projection:
        show_hidden = doc.view_display(sheet, view) == WITH_HIDDEN
        scale = doc.view_scale(sheet, view)

        plain = view.kind not in (SECTION, DETAIL) and not view.breakout
        key = None
        if plain:
            try:
                direction, up = self._plain_direction(doc, sheet, view)
                key = projcache.plain_key(
                    id(shape), direction, up, show_hidden,
                    self._tangents(doc, sheet, view))
            except Exception:
                key = None
        if key is not None:
            kept = self._kept(key, scale, allow_fast=self.draft)
            if kept is not None:
                # nothing to wait for: drop what was asked of a worker
                getattr(self, "_pending", {}).pop((id(sheet), view.id),
                                                  None)
                view._drew_fast = kept[1]
                return kept[0]
            # the model changed a little since this view was last seen:
            # drawn again only where it changed
            mended = self._mended(key, shape, direction, up)
            if mended is not None:
                getattr(self, "_pending", {}).pop((id(sheet), view.id),
                                                  None)
                view._drew_fast = False
                return _scaled(mended, scale)
        if plain:
            handed = getattr(self, "_pending", {}).pop(
                (id(sheet), view.id), None)
            if handed is not None:
                try:
                    lines = hlr.Projection.from_dict(
                        handed.result(timeout=600))
                    if key is not None:
                        projcache.shared().put(key, lines, keep=shape)
                        self._remember(key, shape)
                    return _scaled(lines, scale)
                except Exception:
                    pass        # drawn here instead, as it always was

        if view.kind == SECTION:
            parent = sheet.view(view.parent)
            if parent is None:
                raise ValueError("its parent view is gone")
            return self._section(doc, sheet, view, parent, shape, show_hidden,
                                 scale)
        elif view.kind == DETAIL:
            parent = sheet.view(view.parent)
            if parent is None:
                raise ValueError("its parent view is gone")
            return self._detail(doc, sheet, view, parent, scale)
        # the same as a worker is told, or a view turned by hand was drawn
        # one way here and another way there
        direction, up = self._plain_direction(doc, sheet, view)

        fast = (self.draft and not view.breakout and not view.flat
                and _big(shape))
        view._drew_fast = fast
        if fast:
            projection = hlr.outlines(shape, direction, up)
            if not projection.ok:
                fast = False
                view._drew_fast = False
        if not fast:
            projection = hlr.project(shape, direction, up,
                                     hidden=show_hidden,
                                     tangents=self._tangents(doc, sheet,
                                                             view))
        if key is not None and projection.ok:
            projcache.shared().put(key[:-1] + (fast,), projection,
                                   keep=shape)
            if not fast:
                self._remember(key, shape)
        if len(view.breakout) >= 3 and projection.ok:
            opened = self._break_out(doc, sheet, view, shape, direction, up,
                                     show_hidden, scale, projection)
            if opened is not None:
                projection = opened
        return _scaled(projection, scale)

    def _break_out(self, doc, sheet, view, shape, direction, up,
                   show_hidden: bool, scale: float, whole):
        """Inventor's Break Out: the material inside an outline drawn on
        the view taken away, from the front of the part to a depth, and
        the view drawn again with what that lays bare hatched.  Kept
        centred where the whole view was, so nothing on it moves."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                        BRepBuilderAPI_MakePolygon)
        from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
        from OCP.gp import gp_Pnt, gp_Vec

        frame = hlr.camera(direction, up)
        xd, yd, zd = frame.XDirection(), frame.YDirection(), frame.Direction()
        xd = (xd.X(), xd.Y(), xd.Z())
        yd = (yd.X(), yd.Y(), yd.Z())
        out = (zd.X(), zd.Y(), zd.Z())          # towards the viewer
        cx, cy = whole.centre
        try:
            front = max(sum(kernel.shape_centre(v)[i] * out[i]
                            for i in range(3))
                        for v in kernel.vertices(shape))
        except Exception:
            return None
        depth = max(0.01, view.breakout_depth)
        start = front + 1.0
        polygon = BRepBuilderAPI_MakePolygon()
        for u, v in view.breakout:
            u, v = u / (scale or 1.0) + cx, v / (scale or 1.0) + cy
            p = [xd[i] * u + yd[i] * v + out[i] * start for i in range(3)]
            polygon.Add(gp_Pnt(*p))
        polygon.Close()
        try:
            face = BRepBuilderAPI_MakeFace(polygon.Wire(), True).Face()
            reach = start - (front - depth)
            tool = BRepPrimAPI_MakePrism(
                face, gp_Vec(*[-out[i] * reach for i in range(3)])).Shape()
            cut = BRepAlgoAPI_Cut(shape, tool)
            cut.Build()
            if not cut.IsDone():
                return None
            opened = cut.Shape()
        except Exception:
            return None
        floor = [out[i] * (front - depth) for i in range(3)]
        faces = hlr.cut_faces(opened, floor, out) if view.hatch else []
        projection = hlr.project(opened, direction, up, hidden=show_hidden,
                                 hatch=faces,
                                 tangents=self._tangents(doc, sheet, view))
        if not projection.ok:
            return None
        dx = projection.centre[0] - cx
        dy = projection.centre[1] - cy
        for line in projection.lines:
            line.moved(dx, dy)
        box = projection.box
        projection.box = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
        projection.centre = (cx, cy)
        return projection

    def orientation(self, doc: DrawingDocument, sheet: Sheet,
                    view: View):
        """Which way a view ends up looking, publicly."""
        return self._resolved_orientation(doc, sheet, view)

    def _resolved_orientation(self, doc: DrawingDocument, sheet: Sheet,
                              view: View
                              ) -> Tuple[Tuple[float, float, float],
                                         Tuple[float, float, float]]:
        """Which way a view ends up looking, following projections back."""
        if view.kind == BASE or not view.parent \
                or (view.kind == PROJECTED and view.direction):
            return orientation_of(view)
        parent = sheet.view(view.parent)
        if parent is None:
            return orientation_of(view)
        pd, pu = self._resolved_orientation(doc, sheet, parent)
        if view.kind == PROJECTED:
            dx, dy = view.x - parent.x, view.y - parent.y
            if abs(dx) > 1e-6 and abs(dy) > 1e-6:
                return iso_orientation(pd, pu, dx, dy)
            return projected_orientation(pd, pu, dx, dy, doc.angle)
        return (pd, pu)

    def _cut_plane(self, doc: DrawingDocument, sheet: Sheet, view: View,
                   parent: View, shape: TopoDS_Shape):
        """The plane a section is cut on, from the line drawn for it: a
        point on it and its normal, and what they were worked out from.

        The cut line is in the parent's own paper millimetres, so it has to
        be lifted back into the model before it means anything.
        """
        if len(view.cut) < 4:
            raise ValueError("it has no cut line")
        pd, pu = self._resolved_orientation(doc, sheet, parent)
        parent_scale = doc.view_scale(sheet, parent)
        right = _unit(_cross(_unit(pu), _negate(_unit(pd))))

        x1, y1, x2, y2 = [c / (parent_scale or 1.0) for c in view.cut[:4]]
        mid = ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
        along = (x2 - x1, y2 - y1)
        length = math.hypot(*along) or 1.0
        along = (along[0] / length, along[1] / length)

        # the plane's normal lies on the paper, square to the cut line
        normal = _unit([right[i] * -along[1] + pu[i] * along[0]
                        for i in range(3)])
        # a point on the paper is its place in the parent's own frame less
        # the middle the projection was centred on (hlr.project), so the
        # line is lifted back by adding that middle: with the centre of
        # mass in its place, as this once did, the cut was off by however
        # far the part's centre of mass lies from the middle of its view
        # (a plane drawn through the middle of an L cut it elsewhere)
        if parent.projection is not None:
            middle = parent.projection.centre
            lift = [right[i] * middle[0] + pu[i] * middle[1]
                    for i in range(3)]
        else:
            try:
                lift = list(kernel.shape_centre(shape))
            except Exception:
                lift = [0.0, 0.0, 0.0]
        point = [right[i] * mid[0] + pu[i] * mid[1] + lift[i]
                 for i in range(3)]
        return (point, normal, along, right, pd, pu, lift,
                (x1, y1, x2, y2))

    def _section(self, doc: DrawingDocument, sheet: Sheet, view: View,
                 parent: View, shape: TopoDS_Shape, show_hidden: bool,
                 scale: float) -> hlr.Projection:
        """Cut the model on the line drawn across the parent, and look at
        it."""
        (point, normal, along, right, pd, pu, lift,
         (x1, y1, x2, y2)) = self._cut_plane(doc, sheet, view, parent, shape)
        cut = half_space(shape, point, normal)
        if cut is None or cut.IsNull():
            raise ValueError("the cut line does not pass through the model")
        if view.bounded:
            # only as wide as the line: the part past either end is left
            # out, by a plane square to the line through each end
            side = _unit([right[i] * along[0] + pu[i] * along[1]
                          for i in range(3)])
            for (ex, ey), sign in (((x1, y1), -1.0), ((x2, y2), 1.0)):
                end = [right[i] * ex + pu[i] * ey + lift[i]
                       for i in range(3)]
                cut = half_space(cut, end, [c * sign for c in side])
                if cut is None or cut.IsNull():
                    raise ValueError("the cut line does not pass through "
                                     "the model")

        if view.depth > 0 and not view.slice:
            # only so far behind the cut
            back = [point[i] - normal[i] * view.depth for i in range(3)]
            near = half_space(cut, back, _negate(normal))
            if near is not None and not near.IsNull():
                cut = near

        # Look along the cut normal.  Which way is up then follows the same
        # rule a projected view uses, because a section is read exactly like
        # one: a horizontal cut on a front view is laid out like a top view,
        # and taking the parent's up unchanged would stand it on its side.
        direction = _negate(normal)
        if abs(sum(direction[i] * pu[i] for i in range(3))) > 0.9:
            # the section looks along the parent's up, so what was the
            # parent's viewing direction becomes up on this page
            facing = -1.0 if sum(direction[i] * pu[i]
                                 for i in range(3)) > 0 else 1.0
            up = _unit([facing * c for c in pd])
        else:
            up = pu
        # The faces the knife made are the ones that get hatched.  They are
        # found on the cut solid rather than assumed, because a cut through
        # a hollow part makes several of them and misses others entirely.
        faces = _cut_faces_by_body(cut, point, normal) \
            if view.hatch or view.slice else []
        if view.slice:
            # nothing but what the cut went through
            if not faces:
                raise ValueError("the cut line does not pass through the "
                                 "model")
            cut = kernel.compound([f[0] if isinstance(f, tuple) else f
                                   for f in faces])
            show_hidden = False
            if not view.hatch:
                faces = []
        projection = hlr.project(cut, direction, up, hidden=show_hidden,
                                 hatch=faces,
                                 tangents=self._tangents(doc, sheet, view))
        return _scaled(projection, scale)

    def _detail(self, doc: DrawingDocument, sheet: Sheet, view: View,
                parent: View, scale: float) -> hlr.Projection:
        """Enlarge a circle or a rectangle of the parent, clipping its lines
        to it."""
        if parent.projection is None:
            raise ValueError("its parent has not been drawn")
        if len(view.centre) < 2:
            raise ValueError("it has no area marked on the parent")

        parent_scale = doc.view_scale(sheet, parent)
        cx, cy = view.centre[0], view.centre[1]
        radius = max(1.0, view.radius)
        factor = (scale or 1.0) / (parent_scale or 1.0)
        box = (cx - radius, cy - view.tall, cx + radius, cy + view.tall) \
            if view.tall > 0 else None

        lines: List[hlr.Polyline] = []
        for line in parent.projection.lines:
            if line.kind == hlr.CUT:
                # A cut face is an area, not a run of lines.  Clipping it the
                # way an edge is clipped would leave it open at the circle
                # and the fill would leak out through the gap, so it is cut
                # as a polygon and closed along the circle instead.
                piece = _clip_loop_to_rect(line.points, box) if box else \
                    _clip_loop_to_circle(line.points, cx, cy, radius)
                if len(piece) >= 3:
                    lines.append(hlr.Polyline(
                        [((x - cx) * factor, (y - cy) * factor)
                         for x, y in piece], line.kind, line.group))
                continue
            for piece in _clip_to_rect(line.points, box) if box else \
                    _clip_to_circle(line.points, cx, cy, radius):
                lines.append(hlr.Polyline(
                    [((x - cx) * factor, (y - cy) * factor) for x, y in piece],
                    line.kind))
        if not lines:
            raise ValueError("there is nothing inside the detail %s"
                             % ("rectangle" if box else "circle"))
        if view.bounded:
            # the fence round it, a thin line, as it is on the parent
            r, h = radius * factor, view.tall * factor
            lines.append(hlr.Polyline(
                [(-r, -h), (r, -h), (r, h), (-r, h), (-r, -h)], hlr.SMOOTH)
                if box else hlr.Polyline(
                    [(r * math.cos(math.radians(a)),
                      r * math.sin(math.radians(a)))
                     for a in range(0, 361, 3)], hlr.SMOOTH, 0,
                    (0.0, 0.0, r, 0.0, 360.0)))
        # a detail of a section is still a section: it keeps the fill
        # the box is what is actually in the circle, not the circle: a detail
        # of a corner should not carry a lot of empty paper around with it
        xs = [p[0] for line in lines for p in line.points]
        ys = [p[1] for line in lines for p in line.points]
        return hlr.Projection(lines=lines,
                              box=(min(xs), min(ys), max(xs), max(ys)),
                              hatch=parent.projection.hatch)


def nearest_corner(target, seat: Sequence[float]) -> Tuple[float, float]:
    """The spot on a component a balloon at ``seat`` should point at.

    One of the component's own corners, whichever is closest to where the
    bubble is going - so the arrow lands on the edge of the part facing the
    balloon rather than reaching through the middle of the assembly.
    """
    _path, centre, corners = target
    if not corners:
        return centre
    return min(corners, key=lambda c: math.dist(c, seat))


# A model of at least this many faces goes on as a placeholder first, the
# outline of each of its parts, and its real lines follow from the workers.
# Below it the exact lines are quick enough to wait for: a thousand faces
# project in a third of a second.  Measured on the walking excavator, ten
# thousand faces: exact 7.5 s a view, the tessellated draft that used to go
# first 10.9 s, the outlines a few milliseconds.
DRAFT_FACES = 2500
_FACE_COUNTS: Dict[int, int] = {}


def _subassemblies(path: str, depth: int = 0, seen=None) -> List[str]:
    """The assembly files inside an assembly, read from the files."""
    seen = set() if seen is None else seen
    key = os.path.normcase(os.path.abspath(path))
    if key in seen or depth > 32 or not os.path.isfile(path):
        return []
    seen.add(key)
    out: List[str] = []
    try:
        opened = fileformat.read(path)
        base = os.path.dirname(os.path.abspath(path))
        for component in (opened.geometry or {}).get("components") or []:
            place = str(component.get("path") or "")
            if not place:
                continue
            if not os.path.isabs(place):
                place = os.path.normpath(os.path.join(base, place))
            if fileformat.is_assembly(place):
                out.append(place)
                out += _subassemblies(place, depth + 1, seen)
    except Exception:
        pass
    return out


def _cut_faces_by_body(cut, point, normal) -> List:
    """The faces the knife made, each with which body it is of: an
    assembly's parts cut side by side are hatched differently, so where
    one stops and the next starts can be read."""
    from OCP.TopAbs import TopAbs_SOLID
    solids = list(kernel.explore(cut, TopAbs_SOLID))
    if len(solids) <= 1:
        return hlr.cut_faces(cut, point, normal)
    out = []
    for group, solid in enumerate(solids):
        out += [(face, group) for face in hlr.cut_faces(solid, point,
                                                         normal)]
    return out


def _big(shape) -> bool:
    key = id(shape)
    if key not in _FACE_COUNTS:
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopExp import TopExp_Explorer
        n, ex = 0, TopExp_Explorer(shape, TopAbs_FACE)
        while ex.More() and n < DRAFT_FACES:
            n += 1
            ex.Next()
        if len(_FACE_COUNTS) > 64:
            _FACE_COUNTS.clear()
        _FACE_COUNTS[key] = n
    return _FACE_COUNTS[key] >= DRAFT_FACES


def _scaled(projection: hlr.Projection, scale: float) -> hlr.Projection:
    """A projection in paper millimetres rather than model ones."""
    if abs(scale - 1.0) < 1e-9 or scale <= 0:
        return projection
    for line in projection.lines:
        line.scaled(scale)
    projection.fills = [(colour, [[(x * scale, y * scale) for x, y in tri]
                                  for tri in tris])
                        for colour, tris in getattr(projection, "fills",
                                                    [])]
    projection.box = tuple(c * scale for c in projection.box)
    return projection


def _clip_to_rect(points, box):
    """A polyline cut down to the parts inside a rectangle (Liang-Barsky
    on each segment, joined back up where they run on)."""
    x0, y0, x1, y1 = box
    pieces: List[List[Tuple[float, float]]] = []
    current: List[Tuple[float, float]] = []
    for a, b in zip(points, points[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t0, t1 = 0.0, 1.0
        inside = True
        for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]),
                     (-dy, a[1] - y0), (dy, y1 - a[1])):
            if abs(p) < 1e-12:
                if q < 0:
                    inside = False
                    break
                continue
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
        if not inside or t0 > t1:
            if len(current) >= 2:
                pieces.append(current)
            current = []
            continue
        start = (a[0] + dx * t0, a[1] + dy * t0)
        end = (a[0] + dx * t1, a[1] + dy * t1)
        if current and math.dist(current[-1], start) < 1e-9:
            current.append(end)
        else:
            if len(current) >= 2:
                pieces.append(current)
            current = [start, end]
        if t1 < 1.0:
            pieces.append(current)
            current = []
    if len(current) >= 2:
        pieces.append(current)
    return pieces


def _clip_loop_to_rect(points, box):
    """A closed area cut down to a rectangle (Sutherland-Hodgman), so a
    cut face stays closed and its hatching does not leak."""
    x0, y0, x1, y1 = box
    loop = list(points)
    for inside, cross in (
            (lambda p: p[0] >= x0,
             lambda a, b: (x0, a[1] + (b[1] - a[1]) * (x0 - a[0])
                           / (b[0] - a[0]))),
            (lambda p: p[0] <= x1,
             lambda a, b: (x1, a[1] + (b[1] - a[1]) * (x1 - a[0])
                           / (b[0] - a[0]))),
            (lambda p: p[1] >= y0,
             lambda a, b: (a[0] + (b[0] - a[0]) * (y0 - a[1])
                           / (b[1] - a[1]), y0)),
            (lambda p: p[1] <= y1,
             lambda a, b: (a[0] + (b[0] - a[0]) * (y1 - a[1])
                           / (b[1] - a[1]), y1))):
        if not loop:
            break
        out = []
        for i, here in enumerate(loop):
            before = loop[i - 1]
            if inside(here):
                if not inside(before):
                    out.append(cross(before, here))
                out.append(here)
            elif inside(before):
                out.append(cross(before, here))
        loop = out
    return loop


def cropped_projection(projection: hlr.Projection, crop):
    """Only what is inside the crop rectangle of a view; None when none of
    it is.  The view keeps its place: only its lines and box change."""
    box = (min(crop[0], crop[2]), min(crop[1], crop[3]),
           max(crop[0], crop[2]), max(crop[1], crop[3]))
    lines: List[hlr.Polyline] = []
    for line in projection.lines:
        if line.kind == hlr.CUT:
            piece = _clip_loop_to_rect(line.points, box)
            if len(piece) >= 3:
                lines.append(hlr.Polyline(piece, line.kind, line.group))
            continue
        for piece in _clip_to_rect(line.points, box):
            lines.append(hlr.Polyline(piece, line.kind))
    if not lines:
        return None
    xs = [p[0] for line in lines for p in line.points]
    ys = [p[1] for line in lines for p in line.points]
    projection.lines = lines
    projection.fills = []           # a cropped view is drawn in lines only
    projection.box = (min(xs), min(ys), max(xs), max(ys))
    return projection


def _clip_loop_to_circle(points: Sequence[Tuple[float, float]],
                         cx: float, cy: float, radius: float,
                         sides: int = 64) -> List[Tuple[float, float]]:
    """A closed loop trimmed to a circle, still closed.

    The circle is treated as a many-sided polygon and the loop is cut
    against one edge of it at a time, which is the old Sutherland-Hodgman
    trick.  It only works on a convex clip region, and a circle is about as
    convex as they come.
    """
    loop = [(float(x), float(y)) for x, y in points]
    if len(loop) >= 2 and math.dist(loop[0], loop[-1]) < 1e-9:
        loop = loop[:-1]
    if len(loop) < 3:
        return []
    for i in range(sides):
        angle = 2.0 * math.pi * i / sides
        nx, ny = math.cos(angle), math.sin(angle)
        limit = radius + (cx * nx + cy * ny)
        out: List[Tuple[float, float]] = []
        for j, current in enumerate(loop):
            previous = loop[j - 1]
            here = current[0] * nx + current[1] * ny - limit
            there = previous[0] * nx + previous[1] * ny - limit
            if (here <= 0.0) != (there <= 0.0):
                t = there / (there - here)
                out.append((previous[0] + (current[0] - previous[0]) * t,
                            previous[1] + (current[1] - previous[1]) * t))
            if here <= 0.0:
                out.append(current)
        loop = out
        if not loop:
            return []
    return loop


def _clip_to_circle(points: Sequence[Tuple[float, float]],
                    cx: float, cy: float, radius: float
                    ) -> List[List[Tuple[float, float]]]:
    """The parts of a polyline inside a circle, as separate runs.

    Worked out segment by segment rather than point by point, because the
    interesting cases are the ones with no point inside the circle at all:
    a long outline edge stored as its two ends, crossing clean through a
    small detail circle.  Testing the points would throw that edge away,
    and it is usually the edge the detail was taken to show.
    """
    out: List[List[Tuple[float, float]]] = []
    run: List[Tuple[float, float]] = []

    def flush() -> None:
        if len(run) >= 2:
            out.append(list(run))

    for a, b in zip(points, points[1:]):
        piece = _segment_in_circle(a, b, cx, cy, radius)
        if piece is None:
            flush()
            run.clear()
            continue
        head, tail = piece
        if run and math.dist(run[-1], head) < 1e-9:
            run.append(tail)
        else:
            flush()
            run.clear()
            run.extend((head, tail))
    flush()
    return out


def _segment_in_circle(a: Tuple[float, float], b: Tuple[float, float],
                       cx: float, cy: float, radius: float):
    """The piece of a-b inside the circle, or None if it misses entirely."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    fx, fy = a[0] - cx, a[1] - cy
    qa = dx * dx + dy * dy
    if qa < 1e-18:
        return (a, b) if math.hypot(fx, fy) <= radius else None

    qb = 2.0 * (fx * dx + fy * dy)
    qc = fx * fx + fy * fy - radius * radius
    disc = qb * qb - 4.0 * qa * qc
    if disc < 0.0:
        return None
    root = math.sqrt(disc)
    t0 = max(0.0, (-qb - root) / (2.0 * qa))
    t1 = min(1.0, (-qb + root) / (2.0 * qa))
    if t1 <= t0:
        return None
    return ((a[0] + dx * t0, a[1] + dy * t0),
            (a[0] + dx * t1, a[1] + dy * t1))
