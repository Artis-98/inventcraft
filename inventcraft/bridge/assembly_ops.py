"""Assemblies through the bridge: place, constrain, check, bill of materials.

An assembly holds no geometry of its own. It is a list of *occurrences*
(placed instances of a part or sub-assembly file) and a list of
*constraints* between faces and edges of two of them, which a solver turns
into the occurrences' placements (``core/constraints3d.py``). It has no
feature tree, so there are no build ops here: a change is one of the calls
below, each atomic (a failure puts the assembly back as it was) and each
one undo step, exactly as a ``build`` is for a part.

Occurrence references
---------------------

A face or edge of a placed component is named ``<occurrence>/<reference>``::

    Wheel:1/Hole1.wall[0]        the first hole's bore of the part Wheel,
                                 as placed in occurrence Wheel:1
    Axle:1/Extrusion2.end        the end cap of Axle's second extrusion
    #7/Extrusion1.side(a)        the occurrence with id 7
    Wheel/Hole1.wall[0]          allowed while only one occurrence is Wheel
    Wheel:1/@F:3a7c0e            a handle from find_geometry on the part
    Wheel:1/origin.XY            the part's own XY origin plane (also XZ,
                                 YZ), or an axis: origin.X, origin.Y,
                                 origin.Z, or the origin.point
    Wheel:1                      the whole component (measure, render_view)

The part's own reference (everything after the slash) is the ordinary
reference grammar of ``ic://schema/ref``, resolved *in the component's
part*: by the roles the kernel's history gives each face first, then by
definition, then by fingerprint. The face found is then taken on the body
the assembly placed, and the constraint keeps its roles, so it follows the
part through any change that keeps the face, as a constraint picked by a
person does. Everything is mm and degrees.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from fnmatch import fnmatchcase
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core import bom as core_bom
from ..core import constraints3d as c3
from ..core import fileformat, kernel
from ..core.assembly import (AssemblyConstraint, AssemblyDocument,
                             AssemblyReport, Attachment, Occurrence)
from ..core.naming import ShapeRef
from ..core.params import ExpressionError, evaluate
from . import misses, ops, refs
from .build import set_properties
from .errors import BridgeError
from .workspace import Entry, Workspace, same_path

op = ops.op

ORIGIN_PLANES = ("XY", "XZ", "YZ")
ORIGIN_AXES = ("X", "Y", "Z")
ORIGIN_RE = re.compile(r"^origin\.(XY|XZ|YZ|X|Y|Z|point)$", re.IGNORECASE)

# what each pairing of geometry can be constrained with, for hints
FRAME_WORDS = {c3.PLANE: "a flat face", c3.AXIS: "a cylinder or straight "
               "edge (an axis)", c3.CIRCLE: "a circular edge",
               c3.POINT: "a point"}


# ---------------------------------------------------------------- helpers


def need_assembly(entry: Entry) -> AssemblyDocument:
    if entry.doc_type != "assembly":
        raise BridgeError(
            "WRONG_TYPE", "%s is a %s; this works on assemblies"
            % (entry.handle, entry.doc_type),
            ["new_document(type=\"assembly\") makes one; open_document() "
             "opens an .icasm."])
    d = entry.document
    if any(o.shape is None and not o.error and not o.suppressed
           for o in d.occurrences):
        # an undo (or a reload) leaves the placements and no bodies:
        # read them again before anything looks at the geometry
        d.rebuild()
    return d


def _num(v: float, n: int = 4) -> float:
    return round(float(v), n) + 0.0


def find_occurrence(d: AssemblyDocument, text: Any,
                    what: str = "occurrence") -> Occurrence:
    """An occurrence by name (``Wheel:1``), by id (``#7`` or 7), or by the
    part's name when only one occurrence has it (``Wheel``)."""
    if isinstance(text, int) and not isinstance(text, bool):
        found = d.occurrence(text)
        if found is not None:
            return found
    t = str(text).strip()
    if t.startswith("#") and t[1:].isdigit():
        found = d.occurrence(int(t[1:]))
        if found is not None:
            return found
    for o in d.occurrences:
        if o.name == t:
            return o
    low = t.lower()
    same = [o for o in d.occurrences if o.name.lower() == low]
    if not same:
        same = [o for o in d.occurrences
                if o.name.rsplit(":", 1)[0].lower() == low]
    if len(same) == 1:
        return same[0]
    names = [o.name for o in d.occurrences]
    if len(same) > 1:
        raise BridgeError(
            "NO_OCCURRENCE", "%s: %r names %d occurrences (%s)"
            % (what, t, len(same), ", ".join(o.name for o in same)),
            ["Use the full name, such as %s." % same[0].name])
    raise BridgeError(
        "NO_OCCURRENCE", "%s: no occurrence called %r" % (what, t),
        ["Occurrences: %s" % (", ".join(names) or "none placed yet"),
         "place_component() adds one."])


def split_ref(text: Any, what: str = "ref") -> Tuple[str, str]:
    """``Wheel:1/Hole1.wall[0]`` -> (``Wheel:1``, ``Hole1.wall[0]``)."""
    if not isinstance(text, str) or not text.strip():
        raise BridgeError(
            "BAD_REF", "%s: %r is not a reference" % (what, text),
            ["An occurrence reference is <occurrence>/<reference>, e.g. "
             "Wheel:1/Hole1.wall[0]; see ic://schema/ref."])
    head, slash, rest = text.strip().partition("/")
    return head.strip(), rest.strip()


def component_file(d: AssemblyDocument, o: Occurrence) -> str:
    path = d.component_path(o)
    if not path:
        raise BridgeError(
            "NO_COMPONENT", "%s: its file is not found (%s)"
            % (o.name, o.ref.path or "no path"),
            ["Save the assembly next to its parts, or place the file "
             "again with an absolute path."])
    return path


MOST_PLACED = 400       # parts one find_geometry looks through


def leaf_of(d: AssemblyDocument, text: str):
    """The part inside a sub-assembly that ``Platform:1/Deck panel 3:1/...``
    starts with, seen from the top, its file, and the rest of the text."""
    from ..core.leaves import flat
    opened = flat(d)
    low = text.lower()
    best = max((o for o in opened.active()
                if "/" in (o.name or "")
                and (low + "/").startswith(o.name.lower() + "/")),
               key=lambda o: len(o.name), default=None)
    if best is None:
        return None
    return best, opened.component_path(best), text[len(best.name) + 1:]


def _on_component(d: AssemblyDocument, on: Any) -> Tuple[str, Any]:
    """Which component ``on`` begins with, and the rest of it. Several
    have to be on one component."""
    if isinstance(on, (list, tuple)) and on:
        each = [_on_component(d, one) for one in on]
        if len({of for of, _rest in each}) > 1:
            raise BridgeError("BAD_QUERY", "on: give faces or edges of one "
                              "component")
        return each[0][0], [rest for _of, rest in each]
    text = on.strip().strip("/") if isinstance(on, str) else ""
    inner = leaf_of(d, text) if "/" in text else None
    if inner is not None and inner[2]:
        return inner[0].name, inner[2]
    first, slash, rest = text.partition("/")
    if slash and rest:
        try:
            return find_occurrence(d, first, "on").name, rest
        except BridgeError:
            pass                    # a feature's own Extrude/top
    return "", on


def find_geometry(entry: Entry, what: str, where: Dict[str, Any]
                  ) -> Dict[str, Any]:
    """Faces, edges or vertices of the placed parts, by rule, in the
    assembly's coordinates. ``where["component"]`` is a component, or a
    part inside one; without it, every part that is shown."""
    from ..core.leaves import flat
    d = need_assembly(entry)
    where = dict(where)
    name = where.pop("component", None)
    if "on" in where:
        # a handle as this answers one, Plate:1/@F:ae1c27: the part it is
        # on, and what it is called there
        of, where["on"] = _on_component(d, where["on"])
        if of and name and not (of + "/").lower().startswith(
                str(name).strip().strip("/").lower() + "/"):
            asked = find_occurrence(d, name, "component") \
                if "/" not in str(name) else None
            if asked is None or not (of + "/").startswith(asked.name + "/"):
                raise BridgeError(
                    "BAD_QUERY", "on is a face of %s, and component is %s"
                    % (of, name), ["Leave component out; on says it."])
        name = of or name
    opened = flat(d)
    parts = [o for o in opened.active()
             if o.shape is not None and not o.shape.IsNull()]
    if name:
        text = str(name).strip().strip("/")
        inner = leaf_of(d, text)
        if inner is not None and not inner[2]:
            parts = [inner[0]]
        else:
            top = find_occurrence(d, text, "component")
            parts = [o for o in parts if o.id == top.id
                     or getattr(opened, "top", {}).get(o.id) == top.id]
    else:
        parts = [o for o in parts if o.visible]
    if not parts:
        raise BridgeError("NO_BODY", "there is no part with a body to look "
                          "through")
    if len(parts) > MOST_PLACED:
        raise BridgeError(
            "BAD_QUERY", "that is %d parts; name one with component"
            % len(parts),
            ["where: {\"component\": \"%s\", ...}" % parts[0].name])
    near = where.get("near")
    if near is not None and "at" not in where and len(parts) > 12:
        # only what could hold the nearest few: by how far off its box is
        try:
            p = [float(c) for c in near]
        except (TypeError, ValueError):
            raise BridgeError("BAD_QUERY", "near is [x, y, z]")
        ranked = []
        for o in parts:
            b = kernel.bounding_box(o.placed())
            ranked.append((math.dist(p, [min(max(c, b[i]), b[i + 3])
                                         for i, c in enumerate(p)]),
                           len(ranked), o))
        ranked.sort(key=lambda r: r[:2])
        parts = [o for _d, _n, o in ranked[
            :max(12, 4 * int(where.get("count", 1) or 1))]]
    placed = [(o.name, part_entry(entry, o, opened.component_path(o)),
               o.placement.location()) for o in parts]
    return refs.find_placed(entry, what, where, placed)


def part_entry(entry: Entry, o: Occurrence, path: str = "") -> Entry:
    """The component's part as a document (to resolve references in),
    built from the file the assembly reads, kept until the file changes."""
    d = entry.document
    path = path or component_file(d, o)
    if fileformat.is_assembly(path):
        raise BridgeError(
            "NOT_YET", "%s is a sub-assembly: its faces cannot be named "
            "from here yet" % o.name,
            ["Constrain to its origin planes and axes (%s/origin.XY), or "
             "constrain the parts inside it in their own assembly."
             % o.name])
    key = os.path.normcase(os.path.abspath(path))
    try:
        stamp = (os.path.getmtime(path), o.model_state)
    except OSError:
        raise BridgeError("NO_COMPONENT", "%s: file not found: %s"
                          % (o.name, path))
    held = entry.parts.get(key)
    if held is not None and held[0] == stamp:
        return held[1]
    from ..core.document import Document
    part = Document.load(path)
    if o.model_state:
        try:
            part.model_states.activate(part, o.model_state)
            part.rebuild()
        except Exception:
            pass
    made = Entry("", part, "part")
    entry.parts[key] = (stamp, made)
    return made


def one_bore(shapes: List[Any]) -> bool:
    """Whether several faces are the walls of one round hole or shaft:
    the same axis and the same radius."""
    from ..core import requirements as reqs
    try:
        facts = [reqs.cylinder_facts(s) for s in shapes]
    except Exception:                                   # noqa: BLE001
        return False
    if not facts or any(f is None for f in facts):
        return False
    first = facts[0]
    for f in facts[1:]:
        off = [p - q for p, q in zip(f["origin"], first["origin"])]
        along = sum(p * q for p, q in zip(off, first["axis"]))
        beside = math.sqrt(max(0.0, sum(p * p for p in off) - along ** 2))
        turn = abs(sum(p * q for p, q in zip(f["axis"], first["axis"])))
        if (abs(f["radius"] - first["radius"]) > 1e-4 or beside > 1e-3
                or turn < 1 - 1e-9):
            return False
    return True


class Located:
    """A face, edge or origin feature of a placed component, found."""

    def __init__(self, occurrence: Occurrence, text: str, kind: str,
                 local: Any = None, frame: Optional[c3.Frame] = None,
                 via: str = "", note: str = "") -> None:
        self.occurrence = occurrence
        self.text = text                  # as written
        self.kind = kind                  # face, edge or body
        self.local = local                # in the occurrence's own body
        self.frame = frame                # set for origin planes and axes
        self.via = via
        self.note = note


class AssemblyResolver:
    """Turns occurrence references into geometry, for one assembly.

    ``locate`` finds the piece on the body the assembly placed (in the
    component's own coordinates, which is what a constraint stores);
    ``resolve`` answers as ``refs.Resolver`` does, with shapes where the
    component sits, so ``measure`` and ``render_view`` take them too."""

    def __init__(self, entry: Entry, job: Any = None) -> None:
        self.entry = entry
        self.doc = need_assembly(entry)
        self.notes: List[str] = []

    # the shape of the answer measure, render_view and the like expect
    def resolve(self, ref: Any, what: str = "ref",
                allow: Tuple[str, ...] = ("face", "edge", "vertex")
                ) -> "refs.Resolved":
        if isinstance(ref, (list, tuple)) and len(ref) == 3 and all(
                isinstance(c, (int, float)) and not isinstance(c, bool)
                for c in ref):
            # a point in the assembly, as a part takes one of its own
            if "point" not in allow:
                raise BridgeError("BAD_REF", "%s: a point is not a face or "
                                  "edge" % what)
            return refs.Resolved(json.dumps(list(ref)), "point",
                                 [refs._vertex(ref)], "given")
        got = self.locate(ref, what, allow=allow, inside=True)
        if got.frame is not None:
            raise BridgeError(
                "BAD_REF", "%s: %s is an origin plane or axis, which has "
                "no geometry to measure or draw; it is for constrain()"
                % (what, got.text))
        if got.kind not in allow:
            raise BridgeError(
                "BAD_REF", "%s: %s is a %s; this takes %s"
                % (what, got.text, got.kind, " or ".join(allow)))
        world = got.occurrence.placement.location()
        shape = got.local.Moved(world) if got.local is not None \
            else got.occurrence.placed()
        return refs.Resolved(got.text, got.kind, [shape], got.via, got.note)

    def locate(self, ref: Any, what: str = "ref",
               allow: Tuple[str, ...] = ("face", "edge"),
               inside: bool = False) -> Located:
        """``inside`` reaches into sub-assemblies too, to look at and
        measure; a constraint cannot hold on to what is in one."""
        d = self.doc
        head, rest = split_ref(ref, what)
        occ, path = find_occurrence(d, head, what), ""
        holds = occ
        if rest and not ORIGIN_RE.match(rest):
            inner = leaf_of(d, "%s/%s" % (occ.name, rest))
            if inner is not None:
                occ, path, rest = inner
                if not inside and ORIGIN_RE.match(rest):
                    raise BridgeError(
                        "NOT_YET", "%s: %s/%s is the origin of a part inside "
                        "%s, which a constraint cannot hold on to"
                        % (what, occ.name, rest, holds.name),
                        ["Name a face or edge of the part, or %s/origin.XY."
                         % holds.name])
        text = "%s/%s" % (occ.name, rest) if rest else occ.name
        if occ.shape is None or occ.shape.IsNull():
            raise BridgeError(
                "NO_BODY", "%s: %s has no body (%s)" % (
                    what, occ.name, occ.error or "not built"),
                ["assembly_check() shows which components failed to "
                 "load."])
        if not rest:
            return Located(occ, text, "body", None, None, "definition")
        m = ORIGIN_RE.match(rest)
        if m:
            return self._origin(occ, text, m.group(1))
        path = path or component_file(d, occ)
        part = part_entry(self.entry, occ, path)
        if self.entry.workspace is not None:
            # the part is also open in this host: its handles (from
            # find_geometry) and the names its build gave sketch entities
            # are kept with that document, not in the file
            held = self.entry.workspace.by_path(path)
            if held is not None and held is not part:
                part.handles.update(held.handles)
                part.sketch_names.update(held.sketch_names)
        res = refs.Resolver(part)
        # a reference in a component is the ordinary one, with the same
        # ways of failing; say whose it was
        try:
            found = res.resolve(rest, "%s (in %s)" % (what, occ.name),
                                ("face", "edge"))
        except BridgeError as exc:
            exc.hints = list(exc.hints) + [
                "%s is the part %s; its references are listed in "
                "ic://schema/ref, and find_geometry(doc=<the part>) "
                "finds faces" % (occ.name,
                                 os.path.basename(path))]
            raise
        note = found.note
        if len(found.shapes) != 1 and one_bore(found.shapes):
            # a hole through two lugs has two walls and one axis: either
            # will do to hold it by
            note = "; ".join(n for n in (note, "%s is one bore in %d walls: "
                                         "the first is taken, they share "
                                         "the axis" % (
                                             text, len(found.shapes))) if n)
        elif len(found.shapes) != 1:
            indexed = rest.endswith("]")
            raise BridgeError(
                "AMBIGUOUS_REF", "%s: %s names %d %ss; a constraint takes "
                "exactly one" % (what, text, len(found.shapes), found.kind),
                [("Take one by its handle, from find_geometry on the part "
                  "(\"near\": [x, y, z] finds the one you mean)."
                  if indexed else
                  "Add an index, such as %s[0], or use a more specific "
                  "reference or a handle." % rest)])
        local = self._on_placed(occ, part, found.shapes[0], found.kind, text)
        if holds is not occ and not inside:
            local = self._on_whole(holds, occ, local, found.kind, text)
            occ = holds
        return Located(occ, text, found.kind, local, None, found.via, note)

    @staticmethod
    def _on_whole(whole: Occurrence, leaf: Occurrence, piece: Any,
                  kind: str, text: str) -> Any:
        """A face of a part inside a sub-assembly, on the body the whole
        sub-assembly is here, which is what a constraint holds."""
        there = whole.placement.location().Inverted().Multiplied(
            leaf.placement.location())
        want = piece.Moved(there)
        spot = kernel.shape_centre(want)
        make = kernel.faces if kind == "face" else kernel.edges
        near = [c for c in make(whole.shape) if c.IsPartner(piece)]
        if near:
            hit = min(near, key=lambda c: math.dist(
                kernel.shape_centre(c), spot))
            if math.dist(kernel.shape_centre(hit), spot) <= 0.01:
                return hit
        ref = ShapeRef.capture(want, kind, 0)
        hit = ref.resolve(whole.shape)
        if hit is None or not ref.resolved or math.dist(
                kernel.shape_centre(hit), spot) > 0.01:
            raise BridgeError(
                "STALE_COMPONENT", "%s: %s as placed here does not have the "
                "piece %s names" % (text, whole.name, text),
                ["Save the sub-assembly, then assembly_check() to rebuild "
                 "this one from the files."])
        return hit

    def _origin(self, occ: Occurrence, text: str, what: str) -> Located:
        from ..core.sketch import STANDARD_PLANES
        w = what.upper() if what.lower() != "point" else "point"
        if w in ORIGIN_PLANES:
            n = STANDARD_PLANES[w].normal
            frame = c3.Frame(c3.PLANE, (0.0, 0.0, 0.0),
                             tuple(float(c) for c in n), 0.0,
                             "origin %s plane" % w)
            kind = "face"
        elif w in ORIGIN_AXES:
            axis = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0),
                    "Z": (0.0, 0.0, 1.0)}[w]
            frame = c3.Frame(c3.AXIS, (0.0, 0.0, 0.0), axis, 0.0,
                             "origin %s axis" % w)
            kind = "edge"
        else:
            frame = c3.Frame(c3.POINT, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0),
                             0.0, "origin point")
            kind = "face"
        return Located(occ, text, kind, None, frame, "definition")

    def _on_placed(self, occ: Occurrence, part: Entry, found: Any,
                   kind: str, text: str) -> Any:
        """The piece the part's reference named, on the body the assembly
        placed (the same part, as that file was last built)."""
        make = kernel.faces if kind == "face" else kernel.edges
        mine = make(part.document.shape)
        index = next((i for i, c in enumerate(mine) if c.IsSame(found)),
                     None)
        theirs = make(occ.shape)
        scale = 1e-3 * max(1.0, *(kernel.bounding_box(occ.shape)[3:]))
        if index is not None and len(theirs) == len(mine):
            cand = theirs[index]
            if math.dist(kernel.shape_centre(cand),
                         kernel.shape_centre(found)) <= scale:
                return cand
        # the body the assembly shows is not quite the file as just built
        # (a model state, or a part open in the app with edits): find the
        # piece by what it is
        ref = ShapeRef.capture(found, kind, index or 0)
        hit = ref.resolve(occ.shape)
        if hit is None or not ref.resolved:
            raise BridgeError(
                "STALE_COMPONENT", "%s: the body placed in the assembly "
                "no longer has the piece %s names" % (text, text),
                ["Save the part, then assembly_check() to rebuild the "
                 "assembly from the files."])
        return hit


# ---------------------------------------------------------------- views


def _frame_word(frame: Optional[c3.Frame]) -> str:
    return frame.kind if frame is not None else ""


def transform_of(o: Any) -> Dict[str, Any]:
    """Where a component, or a placement, stands."""
    p = getattr(o, "placement", o)
    w = [float(c) for c in p.rotation]
    angle = math.sqrt(sum(c * c for c in w))
    out: Dict[str, Any] = {"position": [_num(c) for c in p.position]}
    if angle > 1e-9:
        out["rotate"] = {"axis": [_num(c / angle, 5) for c in w],
                         "angle": _num(math.degrees(angle), 4)}
    return out


def parse_transform(spec: Any, what: str = "transform") -> c3.Placement:
    """``{"position": [x,y,z], "rotate": {"axis": [..], "angle": deg}}``,
    or ``"euler": [rx, ry, rz]`` (degrees, about the world X, then Y, then
    Z). Everything optional; mm and degrees."""
    import numpy as np
    if spec in (None, {}):
        return c3.Placement()
    if not isinstance(spec, dict):
        raise BridgeError("BAD_TRANSFORM", "%s must be an object" % what,
                          ["{\"position\":[100,0,0], \"rotate\":{\"axis\":"
                           "[0,0,1], \"angle\":90}}"])
    unknown = set(spec) - {"position", "rotate", "euler"}
    if unknown:
        raise BridgeError(
            "BAD_TRANSFORM", "%s: unknown keys %s" % (
                what, ", ".join(sorted(unknown))),
            ["Keys: position [x,y,z] mm, rotate {axis, angle deg}, "
             "euler [rx,ry,rz] deg."])
    pos = spec.get("position", [0, 0, 0])
    try:
        pos = [float(c) for c in pos]
        assert len(pos) == 3
    except Exception:
        raise BridgeError("BAD_TRANSFORM", "%s.position must be three "
                          "numbers (mm)" % what)
    rotation = [0.0, 0.0, 0.0]
    if "rotate" in spec and "euler" in spec:
        raise BridgeError("BAD_TRANSFORM", "give rotate or euler, not both")
    if "rotate" in spec:
        r = spec["rotate"]
        try:
            axis = np.array([float(c) for c in r["axis"]])
            angle = math.radians(float(r["angle"]))
            norm = float(np.linalg.norm(axis))
            assert len(axis) == 3 and norm > 0
        except Exception:
            raise BridgeError(
                "BAD_TRANSFORM", "%s.rotate needs an axis [x,y,z] and an "
                "angle in degrees" % what)
        rotation = [float(c) for c in axis / norm * angle]
    elif "euler" in spec:
        try:
            rx, ry, rz = [math.radians(float(c)) for c in spec["euler"]]
        except Exception:
            raise BridgeError("BAD_TRANSFORM", "%s.euler must be three "
                              "angles in degrees" % what)
        R = (c3.rotation_matrix([0, 0, rz]) @ c3.rotation_matrix([0, ry, 0])
             @ c3.rotation_matrix([rx, 0, 0]))
        rotation = [float(c) for c in c3.rotation_vector(R)]
    return c3.Placement(pos, rotation)


def occurrence_info(d: AssemblyDocument, o: Occurrence,
                    dof: Optional[int] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "id": o.id, "name": o.name,
        "file": os.path.basename(o.ref.path or o.ref.name or ""),
        "grounded": o.grounded}
    out.update(transform_of(o))
    if o.suppressed:
        out["suppressed"] = True
    if not o.visible:
        out["hidden"] = True
    if o.transparent:
        out["transparent"] = True
    if o.reference:
        out["reference"] = True
    from ..core.rigid import group_of
    group = group_of(d, o.id)
    if group is not None:
        out["fixed_together"] = group.name
    if o.model_state:
        out["model_state"] = o.model_state
    if o.follows:
        target = d.occurrence(o.follows)
        out["follows"] = target.name if target else o.follows
    if o.error:
        out["error"] = o.error
    if dof is not None:
        out["dof"] = dof
    return out


def describe_attachment(d: AssemblyDocument, a: Attachment) -> Dict[str, Any]:
    o = d.occurrence(a.occurrence)
    out: Dict[str, Any] = {"occurrence": o.name if o else a.occurrence}
    if a.text:
        out["ref"] = "%s/%s" % (o.name, a.text) if o else a.text
    if a.frame is not None and a.frame.kind:
        out["geometry"] = a.frame.label or a.frame.kind
    if a.named:
        out["named"] = a.named
    return out


def constraint_info(d: AssemblyDocument, c: AssemblyConstraint
                    ) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "id": c.id, "name": c.name, "kind": c.kind,
        "a": describe_attachment(d, c.a), "b": describe_attachment(d, c.b),
        "offset": c.offset, "summary": c.summary()}
    if c.kind in c3.JOINTS:
        if c.kind in c3.VALUED:
            out["free"] = c.loose
            if c.loose:
                del out["offset"]
        elif c.kind != c3.RIGID:
            del out["offset"]
        if c.kind in c3.GAPPED:
            out["gap"] = c.gap
    if c.low or c.high:
        out["limits"] = [c.low or None, c.high or None]
    if c.flip:
        out["flip"] = True
    if c.about:
        out["about"] = list(c.about)
    if c.suppressed:
        out["suppressed"] = True
    if c.error:
        out["error"] = c.error
    return out


def report_info(report: AssemblyReport) -> Dict[str, Any]:
    out: Dict[str, Any] = {"ok": report.ok, "dof": report.dof,
                           "placed": report.placed,
                           "solver": report.solver}
    if report.missing:
        out["missing"] = list(report.missing)
    if report.errors:
        out["errors"] = list(report.errors)
    if report.warnings:
        out["warnings"] = list(report.warnings)
    return out


def tree(entry: Entry) -> Dict[str, Any]:
    """model_tree's assembly part."""
    d = need_assembly(entry)
    out: Dict[str, Any] = {}
    out["occurrences"] = [dict(occurrence_info(d, o), label=o.label,
                               path=o.ref.path,
                               constraints=len(d.constraints_on(o.id)))
                          for o in d.occurrences]
    out["constraints"] = [constraint_info(d, c) for c in d.constraints]
    out["parameters"] = ops._parameters(d)
    out["rebuild"] = report_info(d.last_report)
    out["unsaved"] = bool(getattr(d, "modified", False))
    return out


# ---------------------------------------------------------------- change


def _problems(d: AssemblyDocument) -> Dict[int, str]:
    def held(c) -> bool:
        # a constraint on a suppressed component is simply not in force
        return all(d.occurrence(att.occurrence) is not None
                   and not d.occurrence(att.occurrence).suppressed
                   for att in (c.a, c.b))
    def empty(c) -> bool:
        # a part just made (create_component) and not modelled yet loads
        # fine with no body: its constraint waits for the body, as in the
        # app, and is not a failure
        return c.error.endswith("has no body") and all(
            not d.occurrence(att.occurrence).error for att in (c.a, c.b))
    return {c.id: c.error for c in d.constraints
            if c.error and not c.suppressed and held(c) and not empty(c)}


def _apply(entry: Entry, mutate, finish, dry_run: bool = False,
           what: str = "change", expected_revision: Optional[int] = None,
           folders: Sequence[str] = ()) -> Dict[str, Any]:
    """One atomic change to an assembly.

    ``folders`` are the ones the change writes files in, a frame's: they
    are put back as they were with it, and are part of its undo step.

    ``mutate()`` edits the document and returns what it made; the
    assembly is then solved. Anything wrong that was not wrong before (a
    component that will not load, a constraint nothing can satisfy) rolls
    the whole change back and raises. ``finish(made, report)`` builds the
    answer while the change is in place. On success the change is one undo
    step (the document's own, so Ctrl+Z in the app takes it back whole)."""
    d = need_assembly(entry)
    ops._check_revision(entry, expected_revision)
    before_state = d.snapshot()
    saved = d._folders_now(list(folders)) if folders else None
    known = _problems(d)
    known_errors = set(d.last_report.errors) | set(d.last_report.missing)
    failure: Optional[Exception] = None
    result: Dict[str, Any] = {}
    try:
        made = mutate()
        report = d.resolve()
        fresh = {i: m for i, m in _problems(d).items() if i not in known}
        new_errors = [e for e in list(report.errors) + list(report.missing)
                      if e not in known_errors]
        if fresh or new_errors:
            names = []
            for i, msg in fresh.items():
                c = d.constraint(i)
                names.append("%s (%s)" % (c.name if c else i, msg))
            message = "; ".join(names + new_errors)
            raise BridgeError(
                "CONSTRAINT_FAILED", "%s: %s" % (what, message),
                ["Nothing was changed. Is the offset or the flip what "
                 "you meant, or does another constraint already place "
                 "this component? assembly_check() lists what each "
                 "component still has free and what conflicts.",
                 "Try flip, a different kind, or remove the older "
                 "constraint first with edit_feature(delete=true)."],
                failed=[c.name for c in d.constraints
                        if c.id in fresh])
        result = finish(made, report)
    except Exception as exc:                         # noqa: BLE001
        failure = exc
    if failure is not None or dry_run:
        if saved is not None:
            d._put_folders(saved)
            d.reload_changed = True
        d.load_dict(json.loads(before_state))
        d.rebuild()
        if failure is not None:
            raise failure
        result["dry_run"] = True
        result["doc"] = entry.handle
        result["revision"] = entry.revision
        return result
    d._undo.append(before_state if saved is None else (before_state, saved))
    del d._undo[:-60]
    d._redo.clear()
    d.modified = True
    entry.touch()
    result["doc"] = entry.handle
    result["revision"] = entry.revision
    result["units"] = ops._units(entry)
    return result


def _stamped(result: Dict[str, Any]) -> Dict[str, Any]:
    """The summary line names the revision the change landed on."""
    result["summary"] = result["summary"].replace(
        "@REV@", str(result["revision"]))
    return result


def _freedom_by_name(d: AssemblyDocument) -> Dict[str, int]:
    f = d.freedom()
    return {o.name: (0 if o.grounded else f.dof.get(o.id, 6))
            for o in d.active() if o.shape is not None}


def _counts(d: AssemblyDocument) -> str:
    return "%d component%s, %d constraint%s" % (
        len(d.occurrences), "" if len(d.occurrences) == 1 else "s",
        len(d.constraints), "" if len(d.constraints) == 1 else "s")


# ---------------------------------------------------------------- place


@op
def place_component(ws: Workspace, doc: str = "", file: str = "",
                    part_doc: str = "", name: str = "",
                    transform: Any = None, grounded: Optional[bool] = None,
                    model_state: str = "", dry_run: bool = False,
                    expected_revision: Optional[int] = None
                    ) -> Dict[str, Any]:
    """Place a part or sub-assembly file in an assembly."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    path = ""
    if part_doc and not file:
        held = ws.get(part_doc)
        path = held.path
        if not path:
            raise BridgeError(
                "BAD_PATH", "%s has never been saved, and an assembly "
                "places files" % held.handle,
                ["save_document(doc=%r, path=<absolute .icpart>) first, "
                 "then place_component(file=that path)." % held.handle])
    elif file:
        path = file
    else:
        raise BridgeError("BAD_VALUE", "give file (an absolute .icpart or "
                          ".icasm path) or part_doc (an open, saved part)")
    path = ops._absolute(path, "place_component")
    if not os.path.exists(path):
        raise BridgeError("NOT_FOUND", "no such file: %s" % path)
    kind = fileformat.type_for_path(path)
    if kind not in (fileformat.PART, fileformat.ASSEMBLY):
        raise BridgeError(
            "BAD_FILE", "%s is not a part or an assembly" % path,
            ["An assembly places .icpart and .icasm files."])
    if d.path and same_path(path, d.path):
        raise BridgeError("BAD_FILE", "an assembly cannot place itself")
    placement = parse_transform(transform)
    label = name.strip() if name else ""
    if label and not re.fullmatch(r"[^/\\]+", label):
        raise BridgeError("BAD_NAME", "name %r cannot hold a slash" % label)

    def mutate():
        o = d.place(path, label=label)
        if transform not in (None, {}):
            o.placement = placement
        if grounded is not None:
            o.grounded = bool(grounded)
        if model_state:
            o.model_state = model_state
        return o

    def finish(o: Occurrence, report: AssemblyReport):
        if o.error:
            raise BridgeError(
                "NO_COMPONENT", "%s: %s" % (o.name, o.error),
                ["Is the file a part that builds? open_document() on it "
                 "shows its errors."])
        dof = _freedom_by_name(d).get(o.name)
        out: Dict[str, Any] = {"occurrence": occurrence_info(d, o, dof)}
        box = kernel.exact_bounding_box(o.placed()) if o.placed() is not None \
            else None
        if box:
            out["bbox"] = [_num(c) for c in box]
        out["assembly"] = report_info(report)
        held = ws.by_path(path)
        if held is not None and getattr(held.document, "modified", False):
            out["warnings"] = [
                "%s has unsaved changes; the assembly places the file as "
                "last saved. save_document it, then assembly_check() "
                "reads the new version" % held.handle]
        out["summary"] = "placed %s (%s) | %s | %s | rev @REV@" % (
            o.name, "grounded" if o.grounded else "free, DOF %s"
            % (dof if dof is not None else "?"), _counts(d),
            report.solver or "placed")
        return out

    return _stamped(_apply(entry, mutate, finish, dry_run,
                           "place_component", expected_revision))


# ---------------------------------------------------------------- constrain


def _offset_text(kind: str, offset: Any, angle: Any) -> str:
    if angle is not None:
        if kind != c3.ANGLE:
            raise BridgeError(
                "BAD_VALUE", "angle is for kind=\"angle\"; use offset for "
                "%s" % kind)
        offset = angle
    if offset is None or offset == "":
        return "0"
    if isinstance(offset, bool):
        raise BridgeError("BAD_VALUE", "offset must be a number or an "
                          "expression")
    return str(offset)


def _joint_said(d: AssemblyDocument, kind: str, offset: Any, angle: Any,
                limits: Any, now: Optional[AssemblyConstraint] = None
                ) -> Dict[str, Any]:
    """What a joint is told: offset is its gap, or along a slider or a
    cylinder where it stands; angle is a hinge's or a rigid one's turn;
    what is not said is free to move."""
    out: Dict[str, Any] = {}

    def text(value, what: str) -> str:
        if isinstance(value, (bool, dict, list)):
            raise BridgeError("BAD_VALUE", "%s must be a number or an "
                              "expression" % what)
        _check_offset(d, str(value), what)
        return str(value)
    if angle not in (None, ""):
        if c3.unit_of(kind) != "deg":
            raise BridgeError("BAD_VALUE", "angle is for hinge and rigid; a "
                              "%s has none to set" % kind)
        out.update(offset=text(angle, "angle"), loose=False)
    if offset not in (None, ""):
        if kind in (c3.SLIDER, c3.CYLINDER):
            out.update(offset=text(offset, "offset"), loose=False)
        elif kind in c3.GAPPED:
            out["gap"] = text(offset, "offset")
        else:
            raise BridgeError("BAD_VALUE", "a ball joint has no offset")
    if limits is not None:
        if kind not in c3.VALUED:
            raise BridgeError("BAD_VALUE", "limits are for %s"
                              % ", ".join(c3.VALUED))
        if limits in ("", [], ()):
            limits = (None, None)
        if not isinstance(limits, (list, tuple)) or len(limits) != 2:
            raise BridgeError("BAD_VALUE", "limits is [least, most]; null "
                              "for a side without one")
        out["low"], out["high"] = (
            "" if v in (None, "") else text(v, "limits") for v in limits)
    if now is None and "loose" not in out:
        out["loose"] = kind in c3.VALUED
    return out


def _about(res: "AssemblyResolver", about: Any, a: Any,
           kind: str) -> Optional[List[float]]:
    """The axis a directed angle turns about, in component a's space."""
    if about in (None, "", False):
        return None
    if kind != c3.ANGLE:
        raise BridgeError("BAD_VALUE", "about is for kind=\"angle\"")
    att = _attach(res, about, "about")
    if att.occurrence != a.occurrence:
        raise BridgeError(
            "BAD_VALUE", "about must be on the same component as a",
            ["Name an axis or a face of a, such as \"<a>/origin.Z\"."])
    n = [float(v) for v in att.frame.direction]
    size = sum(v * v for v in n) ** 0.5
    if att.frame.kind == c3.POINT or size < 1e-9:
        raise BridgeError("BAD_VALUE", "about needs a direction: an axis, "
                          "a round face or a flat one")
    n = [v / size for v in n]
    if abs(sum(p * q for p, q in zip(n, a.frame.direction))) > 1e-3:
        raise BridgeError(
            "BAD_VALUE", "about must be square to a's direction",
            ["For a turn about Z use a = origin.XZ or origin.YZ."])
    return n


def _check_offset(d: AssemblyDocument, text: str, what: str) -> None:
    if not d.component_values:
        # an expression may name a part's parameter (Skeleton_L) before
        # anything in the assembly has used one
        d.refresh_component_values(force=True)
    scope = dict(d.component_values or {})
    try:
        scope.update(d.params.scope())
        evaluate(text, scope)
    except ExpressionError as exc:
        raise BridgeError(
            "BAD_EXPRESSION", "%s %r: %s" % (what, text, exc),
            ["An offset is a number (mm; degrees for an angle) or an "
             "expression over the assembly's parameters "
             "(properties(parameters={...})) and its parts' "
             "(<part>_<name>)."])


def _attach(res: AssemblyResolver, ref: Any, what: str) -> Attachment:
    got = res.locate(ref, what, allow=("face", "edge"))
    if got.kind == "body":
        raise BridgeError(
            "BAD_REF", "%s: %s is a whole component; a constraint holds "
            "on a face or an edge of it" % (what, got.text),
            ["Name a face or edge: %s/Extrusion1.end, or an origin plane "
             "%s/origin.XY." % (got.occurrence.name, got.occurrence.name)])
    d = res.doc
    if got.frame is not None:
        att = Attachment(occurrence=got.occurrence.id, kind=got.kind,
                         ref=None, frame=got.frame)
    else:
        att = d.attach(got.occurrence, got.kind, got.local)
        if att is None:
            raise BridgeError(
                "NOT_MATEABLE", "%s: %s is not a flat face, a cylinder or "
                "cone, or a straight or circular edge, so there is "
                "nothing to constrain with" % (what, got.text),
                ["Pick a flat face, a hole or shaft wall, or a circular "
                 "edge; find_geometry on the part lists them."])
    att.text = got.text.split("/", 1)[1] if "/" in got.text else ""
    if got.note and getattr(res, "notes", None) is not None:
        res.notes.append(got.note)
    return att


def _via(att: Attachment) -> str:
    if att.ref is None:
        return "definition"
    return "role" if att.ref.has_roles else "fingerprint"


@op
def constrain(ws: Workspace, doc: str = "", kind: str = "mate",
              a: Any = None, b: Any = None, offset: Any = None,
              angle: Any = None, flip: bool = False, name: str = "",
              dry_run: bool = False,
              expected_revision: Optional[int] = None,
              about: Any = None, limits: Any = None) -> Dict[str, Any]:
    """Constrain a face or edge of one occurrence to one of another, or
    join them with a joint."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    if kind not in c3.KINDS:
        raise BridgeError(
            "BAD_KIND", "no constraint kind %r" % kind,
            ["Kinds: %s" % "; ".join("%s (%s)" % (k, c3.KIND_HINTS[k])
                                     for k in c3.KINDS)])
    joint: Dict[str, Any] = {}
    if kind in c3.JOINTS:
        joint = _joint_said(d, kind, offset, angle, limits)
        text = joint.pop("offset", "0")
    else:
        text = _offset_text(kind, offset, angle)
        _check_offset(d, text, "offset")
        if limits is not None:
            raise BridgeError("BAD_VALUE", "limits go on a joint here; for "
                              "%s use assembly_tool limits" % kind)
    res = AssemblyResolver(entry)

    def mutate():
        aa = _attach(res, a, "a")
        bb = _attach(res, b, "b")
        if aa.occurrence == bb.occurrence:
            raise BridgeError(
                "SAME_OCCURRENCE", "a and b are both on %s; a constraint "
                "ties two different components"
                % d.occurrence(aa.occurrence).name,
                ["Constrain to another occurrence, or to its origin "
                 "planes."])
        if not c3.compatible(aa.frame, bb.frame, kind):
            raise BridgeError(
                "BAD_PAIRING", "%s does not apply to %s and %s" % (
                    kind, aa.frame.label, bb.frame.label),
                ["a is %s, b is %s." % (FRAME_WORDS.get(aa.frame.kind),
                                        FRAME_WORDS.get(bb.frame.kind)),
                 "mate and flush take any pair except two points (flush "
                 "needs a face or an axis); insert needs two axes or "
                 "circles; tangent a round and a flat or round; angle, "
                 "parallel and every joint but ball anything with a "
                 "direction."])
        c = AssemblyConstraint(kind=kind, a=aa, b=bb, offset=text,
                               flip=bool(flip), name=name or "",
                               about=_about(res, about, aa, kind), **joint)
        if joint:
            from ..core.asmtools import nearer_flip
            c.flip = nearer_flip(d, c) != bool(flip)
        if name and any(x.name == name for x in d.constraints):
            raise BridgeError("BAD_NAME", "a constraint is already "
                              "called %r" % name)
        before = _freedom_by_name(d)
        d.add_constraint(c)
        return c, before, {o.id: tuple(o.placement.position)
                           for o in d.occurrences}

    def finish(made, report: AssemblyReport):
        c, before, stood = made
        after = _freedom_by_name(d)
        landed = []
        for i in (c.a.occurrence, c.b.occurrence):
            o = d.occurrence(i)
            if o is not None and max(abs(p - q) for p, q in zip(
                    stood[i], o.placement.position)) > 1e-4:
                landed.append("%s now at %s, moved %.4g mm" % (
                    o.name, [_num(p, 2) for p in o.placement.position],
                    math.dist(stood[i], o.placement.position)))
        # an end on the assembly itself (GitHub #46) has no component
        names = [d.occurrence(i).name if d.occurrence(i) else "Assembly"
                 for i in (c.a.occurrence, c.b.occurrence)]
        moved = {n: (before.get(n), after.get(n)) for n in names
                 if before.get(n) != after.get(n)}
        out: Dict[str, Any] = {
            "constraint": constraint_info(d, c),
            "via": {"a": _via(c.a), "b": _via(c.b)},
            "dof": {n: after.get(n) for n in names},
            "assembly": report_info(report)}
        warns: List[str] = []
        # counted over the assembly: a joint between two parts that are
        # both still free holds them to each other, and either can go
        # anywhere yet
        if sum(before.get(n, 0) for n in names) == sum(
                after.get(n, 0) for n in names) \
                and c.id in d.freedom().redundant:
            warns.append(
                "%s took no freedom away: it repeats what the others "
                "already hold, or the components were already placed "
                "so" % c.name)
        if c.error:
            warns.append("%s: %s" % (c.name, c.error))
        if warns:
            out["warnings"] = warns
        if res.notes:
            out["notes"] = list(dict.fromkeys(res.notes))
        out["occurrences"] = [occurrence_info(d, d.occurrence(i), after.get(
            d.occurrence(i).name)) for i in (c.a.occurrence, c.b.occurrence)
            if d.occurrence(i) is not None]
        change = ", ".join("%s DOF %s -> %s" % (n, v[0], v[1])
                           for n, v in moved.items()) or "no DOF change"
        out["summary"] = "%s %s %s <-> %s ok | %s | %s | rev @REV@" % (
            c.name, "(%s)" % kind if c.name.lower() != kind else "",
            c.a.text and "%s/%s" % (names[0], c.a.text) or names[0],
            c.b.text and "%s/%s" % (names[1], c.b.text) or names[1],
            change, "; ".join(landed) or "nothing moved")
        return out

    return _stamped(_apply(entry, mutate, finish, dry_run, "constrain",
                           expected_revision))


# ---------------------------------------------------------------- create


_ASSEMBLY_PLANES = {"XY": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
                    "XZ": ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
                    "YZ": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))}


@op
def create_component(ws: Workspace, doc: str = "", file: str = "",
                     on: Any = "XY", name: str = "", dry_run: bool = False,
                     expected_revision: Optional[int] = None
                     ) -> Dict[str, Any]:
    """A new, empty part made in the assembly, as Inventor's Create
    Component: saved at ``file`` and placed with its XY plane on ``on``,
    a flat face (Bracket:1/Extrusion1.end), a part's origin plane
    (Bracket:1/origin.XZ) or the assembly's own XY, XZ or YZ. On a face
    it is held there by a Flush; on the assembly's plane it is grounded.
    Its first sketch then goes on its XY plane, which is that face."""
    import numpy as np
    from ..core.document import Document
    entry = ws.get(doc)
    d = need_assembly(entry)
    path = ops._absolute(file, "create_component")
    if fileformat.type_for_path(path) != fileformat.PART:
        raise BridgeError("BAD_FILE", "%s is not a .icpart path" % path)
    if os.path.exists(path):
        raise BridgeError("WOULD_OVERWRITE", "%s already exists" % path,
                          ["Name a new file; place_component() places an "
                           "existing one."])
    label = name.strip() if name else os.path.splitext(
        os.path.basename(path))[0]
    plane = str(on or "XY").strip()
    res = AssemblyResolver(entry)
    target: Optional[Attachment] = None
    if plane.upper() in _ASSEMBLY_PLANES:
        normal, xdir = _ASSEMBLY_PLANES[plane.upper()]
        origin = (0.0, 0.0, 0.0)
    else:
        target = _attach(res, on, "on")
        if target.frame.kind != c3.PLANE:
            raise BridgeError(
                "NOT_FLAT", "on: %s is not flat; a new part's first sketch "
                "goes on a flat face or a plane" % plane,
                ["Name a flat face, or an origin plane like "
                 "%s/origin.XY." % plane.split("/", 1)[0]])
        host = d.occurrence(target.occurrence)
        normal = host.placement.apply_direction(target.frame.direction)
        origin = host.placement.apply_point(target.frame.origin)
        xdir = (1.0, 0.0, 0.0)
    n = np.asarray(normal, dtype=float)
    n = n / max(np.linalg.norm(n), 1e-12)
    x = np.asarray(xdir, dtype=float)
    x = x - n * float(x @ n)
    if np.linalg.norm(x) < 1e-9:
        x = np.asarray((0.0, 1.0, 0.0)) - n * n[1]
    x = x / np.linalg.norm(x)
    turn = np.column_stack((x, np.cross(n, x), n))

    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    Document().save(path)

    def mutate():
        o = d.place(path, label=label)
        o.placement = c3.Placement([float(c) for c in origin],
                                   list(c3.rotation_vector(turn)))
        if target is not None:
            o.grounded = False
            d.add_constraint(AssemblyConstraint(
                kind=c3.FLUSH, a=target,
                b=Attachment(occurrence=o.id, kind="face", ref=None,
                             frame=c3.Frame(c3.PLANE, (0.0, 0.0, 0.0),
                                            (0.0, 0.0, 1.0), 0.0,
                                            "origin XY plane"),
                             text="origin.XY")))
        else:
            o.grounded = True
        return o

    def finish(o: Occurrence, report: AssemblyReport):
        dof = _freedom_by_name(d).get(o.name)
        return {"occurrence": occurrence_info(d, o, dof), "path": path,
                "assembly": report_info(report),
                "next": ["open_document(path=%r), sketch on its XY plane "
                         "(which lies on %s), extrude, save_document(); "
                         "assembly_check() then shows it in place"
                         % (path, plane)],
                "summary": "created %s on %s, %s | %s | rev @REV@" % (
                    o.name, plane, "grounded" if o.grounded
                    else "flush to it", _counts(d))}

    try:
        result = _apply(entry, mutate, finish, dry_run, "create_component",
                        expected_revision)
    except Exception:
        if os.path.exists(path):
            os.remove(path)
        raise
    if dry_run and os.path.exists(path):
        os.remove(path)
    return _stamped(result)


# ---------------------------------------------------------------- edit


def _find_item(d: AssemblyDocument, feature: Any):
    """An occurrence or a constraint, by name or id."""
    t = str(feature).strip()
    for c in d.constraints:
        if c.name == t:
            return "constraint", c
    if t.startswith("#") and t[1:].isdigit():
        i = int(t[1:])
        c = d.constraint(i)
        if c is not None:
            return "constraint", c
    try:
        return "occurrence", find_occurrence(d, feature, "feature")
    except BridgeError as exc:
        low = t.lower()
        for c in d.constraints:
            if c.name.lower() == low:
                return "constraint", c
        exc.hints = ["Constraints: %s" % (", ".join(c.name for c in
                                                    d.constraints)
                                          or "none")] + exc.hints
        raise


def edit_item(ws: Workspace, entry: Entry, feature: Any,
              params: Optional[Dict[str, Any]], suppress: Optional[bool],
              delete: bool, delete_dependents: bool, rename: str,
              dry_run: bool, expected_revision: Optional[int]
              ) -> Dict[str, Any]:
    """edit_feature on an assembly: an occurrence or a constraint."""
    d = need_assembly(entry)
    what, item = _find_item(d, feature)
    params = dict(params or {})
    users = ([c for c in d.constraints if c.uses(item.id)]
             if what == "occurrence" else [])
    dependents = [{"id": c.id, "name": c.name, "type": "constraint"}
                  for c in users]
    changing = bool(params or suppress is not None or delete or rename)
    if not changing:
        info = (occurrence_info(d, item) if what == "occurrence"
                else constraint_info(d, item))
        return {"doc": entry.handle, "revision": entry.revision,
                "feature": dict(info, type=what), "dependents": dependents,
                "summary": "%s %s" % (what, getattr(item, "name", ""))}
    if delete and users and not delete_dependents:
        raise BridgeError(
            "HAS_DEPENDENTS", "%s is used by %s" % (
                item.name, ", ".join(c.name for c in users)),
            ["Pass delete_dependents: true to remove those constraints as "
             "well."], dependents=dependents)
    allowed = ({"transform", "grounded", "visible", "transparent",
                "model_state", "reference"}
               if what == "occurrence" else
               {"offset", "angle", "flip", "kind", "a", "b", "about",
                "limits", "free", "gap"})
    unknown = set(params) - allowed
    if unknown:
        raise BridgeError(
            "BAD_VALUE", "%s has no field %s" % (
                what, ", ".join(sorted(unknown))),
            ["An %s takes %s in params." % (what, ", ".join(sorted(
                allowed)))])
    res = AssemblyResolver(entry)
    gone: List[str] = []

    def mutate():
        if delete:
            if what == "occurrence":
                gone.extend(c.name for c in users)
                d.remove_occurrence(item.id)
            else:
                d.remove_constraint(item.id)
            return None
        if rename:
            if what == "occurrence":
                if any(o is not item and o.name == rename
                       for o in d.occurrences):
                    raise BridgeError("BAD_NAME", "%r is taken" % rename)
                item.name = rename
            else:
                if any(c is not item and c.name == rename
                       for c in d.constraints):
                    raise BridgeError("BAD_NAME", "%r is taken" % rename)
                item.name = rename
        if suppress is not None:
            item.suppressed = bool(suppress)
        if what == "occurrence":
            if "transform" in params:
                item.placement = parse_transform(params["transform"],
                                                 "params.transform")
            if "grounded" in params:
                d.ground(item.id, bool(params["grounded"]))
            if "reference" in params:
                item.reference = bool(params["reference"])
            if "visible" in params:
                item.visible = bool(params["visible"])
            if "transparent" in params:
                item.transparent = bool(params["transparent"])
            if "model_state" in params:
                item.model_state = str(params["model_state"] or "")
        else:
            kind = params.get("kind", item.kind)
            if kind not in c3.KINDS:
                raise BridgeError("BAD_KIND", "no constraint kind %r"
                                  % kind)
            if "gap" in params:
                # what model_tree calls it; to constrain it is the offset
                if kind not in c3.GAPPED:
                    raise BridgeError(
                        "BAD_VALUE", "gap is for %s; a %s takes offset"
                        % (", ".join(c3.GAPPED), kind) if kind != c3.BALL
                        else "a ball joint has no gap")
                if params.get("offset") not in (None, "", params["gap"]):
                    raise BridgeError("BAD_VALUE", "gap and offset are the "
                                      "same thing here; give one")
                params["offset"] = params.pop("gap")
            was, item.kind = item.kind, kind
            if kind in c3.JOINTS:
                if was != kind:
                    item.offset, item.gap = "0", "0"
                    item.low = item.high = ""
                    item.loose = kind in c3.VALUED
                for key, value in _joint_said(
                        d, kind, params.get("offset"), params.get("angle"),
                        params.get("limits"), item).items():
                    setattr(item, key, value)
                if "free" in params and kind in c3.VALUED:
                    from ..core.asmtools import present_value
                    if not params["free"] and item.loose:
                        now = present_value(d, item)
                        item.offset = "%.6g" % (now or 0.0)
                    item.loose = bool(params["free"])
                if {"a", "b", "kind", "flip"} & set(params):
                    item.across = None
            elif {"limits", "free"} & set(params):
                raise BridgeError("BAD_VALUE", "limits and free are a "
                                  "joint's; use assembly_tool limits")
            elif "offset" in params or "angle" in params:
                text = _offset_text(kind, params.get("offset"),
                                    params.get("angle"))
                _check_offset(d, text, "offset")
                item.offset = text
            if "flip" in params:
                item.flip = bool(params["flip"])
            for side in ("a", "b"):
                if side in params:
                    att = _attach(res, params[side], side)
                    setattr(item, side, att)
            if "about" in params:
                item.about = _about(res, params["about"], item.a, kind)
                item.solution = ""      # its axis says which it is
            elif "a" in params or kind != c3.ANGLE:
                item.about = None       # it was an axis of the old one
                item.solution = ""
            if item.a.occurrence == item.b.occurrence:
                raise BridgeError("SAME_OCCURRENCE",
                                  "a and b are on one component")
            if not c3.compatible(item.a.frame, item.b.frame, item.kind):
                raise BridgeError(
                    "BAD_PAIRING", "%s does not apply to %s and %s" % (
                        item.kind, item.a.frame.label, item.b.frame.label))
        return None

    def finish(_made, report: AssemblyReport):
        out: Dict[str, Any] = {"assembly": report_info(report),
                               "dependents": dependents}
        if delete:
            out["removed"] = [item.name] + gone
            out["summary"] = "removed %s%s | %s | %s | rev @REV@" % (
                item.name, (" and " + ", ".join(gone)) if gone else "",
                _counts(d), report.solver or "solved")
        else:
            info = (occurrence_info(d, item) if what == "occurrence"
                    else constraint_info(d, item))
            out["changed"] = [item.name]
            out["feature"] = dict(info, type=what)
            out["summary"] = "changed %s | %s | %s | rev @REV@" % (
                item.name, _counts(d), report.solver or "solved")
            if what == "constraint" and ("offset" in params
                                         or "angle" in params):
                note = _not_as_said(d, item)
                if note:
                    out["warnings"] = [note]
                    out["summary"] += " | " + note
        return out

    return _stamped(_apply(entry, mutate, finish, dry_run, "edit_feature",
                           expected_revision))


def _not_as_said(d: AssemblyDocument, c) -> str:
    """Why a constraint does not stand at the value it was given."""
    from ..core import asmtools
    link = asmtools.driving(d, c)
    if link is not None:
        return "%s is set by the %s joint from %s, not by its own value" % (
            c.name, link.kind, d.constraint(link.driver).name)
    scope = dict(d.component_values or {})
    scope.update(d.params.scope())
    if c.loose:
        return ""
    said = asmtools._eval(c.offset or "0", scope, 0.0)
    held = asmtools.clamp(d, c, said)
    if abs(held - said) > 1e-9:
        return "%s stops at its limit, %g" % (c.name, held)
    return ""


def properties(ws: Workspace, entry: Entry, parameters: Optional[Dict],
               remove: Optional[List[str]], props: Optional[Dict],
               material: str, expected_revision: Optional[int],
               appearance: str = "") -> Dict[str, Any]:
    """properties() on an assembly: its own parameters (offsets and angles
    may be expressions over them), iProperties and material."""
    d = need_assembly(entry)
    changed = bool(parameters or remove or props or material or appearance)
    known = set(d.params.names())
    if changed:
        def mutate():
            for pname, spec in (parameters or {}).items():
                if isinstance(spec, dict) and "link" in spec:
                    # taken from another file: {"W": {"link": file, "of"?}}
                    from ..core import paramlink
                    of = str(spec.get("of") or pname)
                    try:
                        made = paramlink.link(d, ops._absolute(
                            str(spec["link"]), "link"), [of])
                        if of != pname:
                            d.params.rename(made[0], pname)
                    except (ValueError, OSError) as exc:
                        raise BridgeError("BAD_VALUE", str(exc))
                    continue
                expr, comment = ((spec.get("expression", spec.get("value")),
                                  spec.get("comment"))
                                 if isinstance(spec, dict) else (spec, None))
                if pname in d.params:
                    if expr is not None:
                        d.params.set_expression(pname, str(expr))
                    if comment is not None:
                        d.params[pname].comment = str(comment)
                elif expr is not None:
                    d.params.add(pname, str(expr), comment=comment or "")
                else:
                    raise BridgeError("BAD_VALUE",
                                      "%s needs an expression" % pname)
            for pname in (remove or []):
                if pname in d.params:
                    d.params.remove(pname)
            set_properties(d, props, material, appearance)
            d.params.evaluate_all()
            bad = [p for p in ops._parameters(d) if p.get("error")]
            if bad:
                raise BridgeError("BAD_EXPRESSION", "; ".join(
                    "%s: %s" % (p["name"], p["error"]) for p in bad))
            return None

        def finish(_made, report):
            return {"assembly": report_info(report)}

        _apply(entry, mutate, finish, False, "properties",
               expected_revision)
    made = [n for n in d.params.names() if n not in known]
    stray = misses.stray_parameters(d, known)
    return {"doc": entry.handle, "revision": entry.revision,
            **({"created_parameters": made} if made else {}),
            **({"warnings": stray} if stray else {}),
            "parameters": ops._parameters(d),
            "properties": dict(d.properties), "material": d.material,
            "appearance": d.appearance,
            "rebuild": report_info(d.last_report)}


# ---------------------------------------------------------------- check


def _pair_patterns(allow: Any) -> List[Tuple[str, str]]:
    """``allow`` as pairs of name patterns."""
    out = []
    for item in allow or ():
        if (not isinstance(item, (list, tuple)) or len(item) != 2
                or not all(isinstance(v, str) for v in item)):
            raise BridgeError(
                "BAD_VALUE", "allow is a list of name pairs, not %r" % (item,),
                ['[["Wing:1", "Fuselage:1"], ["*rim*", "*piston*"]]: * '
                 "matches anything."])
        out.append((item[0], item[1]))
    return out


def _opened(d, a: int, b: int, min_volume: float, cache: Dict[str, Any]
            ) -> Optional[List[Tuple[Any, Any, Any, float]]]:
    """Which parts inside two overlapping components overlap, when either
    is a sub-assembly: (part, part, their common body, its volume). None
    where neither can be opened."""
    from ..core.leaves import Flat, flat
    view = cache.setdefault("flat", flat(d))
    if not isinstance(view, Flat):
        return None
    inside = [[o for o in view.inside(i) if o.visible and o.shape is not None]
              for i in (a, b)]
    inside = [[o for o in part if not o.reference] for part in inside]
    if len(inside[0]) < 2 and len(inside[1]) < 2:
        return None
    boxes = cache.setdefault("boxes", {})

    def body(o):
        if o.id not in boxes:
            shape = o.placed()
            boxes[o.id] = (shape, kernel.bounding_box(shape))
        return boxes[o.id]
    out = []
    for p in inside[0]:
        sp, bp = body(p)
        for q in inside[1]:
            sq, bq = body(q)
            if any(bp[k + 3] < bq[k] + 1e-6 or bq[k + 3] < bp[k] + 1e-6
                   for k in range(3)):
                continue
            try:
                common, vol = kernel.overlap(sp, sq)
            except Exception:                           # noqa: BLE001
                return None
            if vol > min_volume:
                out.append((p, q, common, vol))
    return out


def _within(view, shown) -> List[Tuple[Any, Any]]:
    """The pairs of parts inside the same sub-assembly whose boxes meet, by
    id, each sub-assembly that is the same file in the same pose once."""
    from ..core.leaves import Flat
    if not isinstance(view, Flat):
        return []
    out, done = [], set()
    for top in dict.fromkeys(view.top[o.id] for o in view.occurrences):
        if top not in shown:
            continue
        inside = [o for o in view.inside(top) if o.visible
                  and o.shape is not None and not o.reference]
        if len(inside) < 2:
            continue
        holder = view.source.occurrence(top)
        mark = (view.source.component_path(holder), holder.state_key)
        if mark in done:
            continue
        done.add(mark)
        beads = {frozenset((p.id, q.id)) for p in inside if p.weld
                 for q in inside if q.id != p.id}
        boxes = [kernel.bounding_box(o.placed()) for o in inside]
        for i, a in enumerate(boxes):
            for j in range(i + 1, len(boxes)):
                b = boxes[j]
                if any(a[k + 3] < b[k] + 1e-6 or b[k + 3] < a[k] + 1e-6
                       for k in range(3)) or frozenset(
                           (inside[i].id, inside[j].id)) in beads:
                    continue
                out.append((inside[i].id, inside[j].id))
    return out


def find_interference(d: AssemblyDocument, min_volume: float = 0.01,
                      budget: float = 45.0, start: int = 0,
                      allow: Any = None, progress=None,
                      cancelled=None, pair_limit=None, focus=None,
                      against=None, moved=None) -> Dict[str, Any]:
    """Which placed components share volume, and how much.

    The pairs whose boxes meet are numbered in a fixed order. A check
    that runs out of ``budget`` says where to ``start`` the next from, so
    one of any size can be finished. An overlap that matches a pair in
    ``allow`` is meant: it is reported apart and is not a fault. So is a
    library screw's thread in the hole tapped for it, under ``threads``.

    ``focus`` (ids) keeps to the pairs one of them is in. With ``against``
    (ids) the other has to be one of those. ``moved``, a location in the
    assembly, tries the ones in ``focus`` there, as one, without moving
    them: they are then only tested against the others.
    """
    from ..core.asmcheck import fasteners_in, in_thread
    from ..core.leaves import flat
    opened: Dict[str, Any] = {"flat": flat(d)}
    screws = {f.occurrence.id: f for f in fasteners_in(opened["flat"])}
    threads: List[Dict[str, Any]] = []
    meant = _pair_patterns(allow)
    used = set()
    live = [o for o in d.active() if o.shape is not None and o.visible
            and not o.reference]
    placed = {o.id: o.placed().Moved(moved) if moved is not None
              and o.id in focus else o.placed() for o in live}
    if moved is not None:
        against = {o.id for o in live} if against is None else set(against)
        against -= set(focus)
        screws = {}             # where a thread is, is where it was
    boxes = {i: kernel.bounding_box(s) for i, s in placed.items()
             if s is not None}
    names = {o.id: o.name for o in live}
    # a bead is laid on the parts it joins and touches both all along
    beads = {frozenset((o.id, o.weld.get(side))) for o in live if o.weld
             for side in ("a", "b")}
    ids = list(boxes)
    near: List[Tuple[Any, Any]] = []
    # For single-component checks, only inspect the selected rows and
    # columns. Preserve the same pair order so continuation stays stable.
    selected = [i for i, oid in enumerate(ids) if focus and oid in focus]
    for i, a in enumerate(ids):
        ba = boxes[a]
        later = (ids[i + 1:] if focus is None or a in focus else
                 [ids[j] for j in selected if j > i])
        for b in later:
            if against is not None and not (a in focus and b in against
                                            or b in focus and a in against):
                continue
            bb = boxes[b]
            if (ba[3] < bb[0] + 1e-6 or bb[3] < ba[0] + 1e-6
                    or ba[4] < bb[1] + 1e-6 or bb[4] < ba[1] + 1e-6
                    or ba[5] < bb[2] + 1e-6 or bb[5] < ba[2] + 1e-6
                    or frozenset((a, b)) in beads):
                continue
            near.append((a, b))
    # the parts inside each sub-assembly against each other: it is one body
    # to the assembly it is in, so what overlaps in it is only seen opened.
    # One that is placed many times is looked into once
    within: Dict[Tuple[Any, Any], Tuple[Any, Any]] = {}
    if focus is None:
        for pair in _within(opened["flat"], set(boxes)):
            near.append(pair)
            within[pair] = pair
            for o in (opened["flat"].occurrence(i) for i in pair):
                if o.id not in placed:
                    placed[o.id], names[o.id] = o.placed(), o.label
    first = int(start or 0)
    if not 0 <= first <= len(near):
        raise BridgeError("BAD_VALUE", "start is %d; there are %d pairs"
                          % (first, len(near)))
    started = time.perf_counter()
    pairs: List[Dict[str, Any]] = []
    expected: List[Dict[str, Any]] = []
    failed: List[str] = []
    at = first
    while at < len(near):
        if pair_limit and at - first >= pair_limit:
            break
        # one at least, so a resumed check always gets further
        if at > first and (time.perf_counter() - started > budget
                           or (cancelled and cancelled())):
            break
        a, b = near[at]
        at += 1
        if progress:
            progress(at, len(near), "%s / %s" % (names[a], names[b]))
        try:
            common, vol = kernel.overlap(placed[a], placed[b])
        except Exception:                            # noqa: BLE001
            failed.append("%s / %s" % (names[a], names[b]))
            continue
        if vol <= min_volume:
            continue

        def entry_for(name_a, name_b, body, size) -> Dict[str, Any]:
            # the quick box of a piece of a spline face is that whole
            # face's: an overlap 1 long was reported as 20
            each = [kernel.exact_bounding_box(s)
                    for s in kernel.pieces(body)]
            box = ([min(b[k] for b in each) for k in range(3)]
                   + [max(b[k] for b in each) for k in range(3, 6)])
            # a mirrored pair overlaps twice: point at one, not between
            main = max(each, key=lambda b: sum((b[k + 3] - b[k]) ** 2
                                               for k in range(3)))
            return {"a": name_a, "b": name_b,
                    "volume_mm3": _num(size, 3),
                    "overlap_bbox": [_num(c, 3) for c in box],
                    "at": [_num((main[k] + main[k + 3]) / 2, 2)
                           for k in range(3)]}
        found = entry_for(names[a], names[b], common, vol)
        match = [n for n, (p, q) in enumerate(meant)
                 if fnmatchcase(names[a], p) and fnmatchcase(names[b], q)
                 or fnmatchcase(names[a], q) and fnmatchcase(names[b], p)]
        used.update(match)
        if match:
            expected.append(found)
        else:
            # a sub-assembly is opened, to say which part of it, and to
            # know a screw in it for one
            deep = None if (a, b) in within or moved is not None else _opened(
                d, a, b, min_volume, opened)
            if deep:
                faults = [x for x in deep if not any(
                    o.id in screws and in_thread(x[2], screws[o.id])
                    for o in x[:2])]
                for p, q, body, size in deep:
                    (pairs if any(p is x[0] and q is x[1] for x in faults)
                     else threads).append(entry_for(p.label, q.label, body,
                                                    size))
            elif any(i in screws and in_thread(common, screws[i])
                     for i in (a, b)):
                threads.append(found)
            else:
                pairs.append(found)
    pairs.sort(key=lambda p: -p["volume_mm3"])
    out: Dict[str, Any] = {
        "count": len(pairs), "pairs": pairs, "pairs_tested": at - first,
        "pairs_total": len(near), "complete": at >= len(near),
        "components": len(live), "min_volume_mm3": min_volume}
    if threads:
        out["threads"] = {"count": len(threads),
                          "pairs": sorted("%s / %s" % (p["a"], p["b"])
                                          for p in threads),
                          "note": "screws in holes tapped for them, not "
                                  "clashes"}
    if meant:
        out["allowed"] = {"count": len(expected),
                          "pairs": sorted({"%s / %s" % (p["a"], p["b"])
                                           for p in expected})}
        if not first and at >= len(near):
            unused = [list(meant[n]) for n in range(len(meant))
                      if n not in used]
            if unused:
                out["allow_unused"] = unused
    if first:
        out["from"] = first         # the ones before were an earlier call's
    if at < len(near):
        out["not_tested"] = len(near) - at
        out["next_start"] = at
        paged = pair_limit and at - first >= pair_limit
        out["note"] = ("%s; %d pairs not tested: call again with start=%d, "
                       "or a %s" % (
                           "stopped at the limit of %d pairs" % pair_limit
                           if paged else "stopped after %.0f s"
                           % (time.perf_counter() - started),
                           len(near) - at, at,
                           "higher limit" if paged else "longer budget"))
    if failed:
        out["failed"] = failed
    return out


@op
def assembly_check(ws: Workspace, doc: str = "", interference: bool = True,
                   min_volume: float = 0.01, rebuild: bool = True,
                   interference_budget: float = 45.0, start: int = 0,
                   allow: Any = None, reviews: Optional[List[str]] = None
                   ) -> Dict[str, Any]:
    """Degrees of freedom per component, failing or redundant constraints,
    and interference between components."""
    supported = ("play", "order", "fasteners", "tool_access", "thermal", "tip_over")
    if reviews and (not isinstance(reviews, list)
                    or any(name not in supported for name in reviews)):
        raise BridgeError("BAD_VALUE", "Choose reviews from " + ", ".join(supported))
    entry = ws.get(doc)
    d = need_assembly(entry)
    report = d.rebuild() if rebuild else d.resolve()
    f = d.freedom()
    occurrences = []
    for o in d.occurrences:
        info = occurrence_info(d, o)
        if o.suppressed:
            info["status"] = "suppressed"
        elif o.shape is None:
            info["status"] = "no body"
        elif o.grounded:
            info["dof"] = 0
            info["status"] = "grounded"
        else:
            dof = 0 if o.weld or o.pattern else f.dof.get(o.id, 6)
            info["dof"] = dof
            info["status"] = ("fully constrained" if dof == 0
                              else "under-constrained"
                              if d.constraints_on(o.id) else "unconstrained")
            if o.follows:
                info["status"] = "follows another component"
            if o.pattern:
                info["dof"], info["status"] = 0, "placed by its pattern"
        info["constraints"] = len(d.constraints_on(o.id))
        occurrences.append(info)
    failed = [dict(constraint_info(d, c), error=c.error)
              for c in d.constraints if c.error and not c.suppressed]
    redundant = [d.constraint(i).name for i in f.redundant
                 if d.constraint(i) is not None]
    loose = [o["name"] for o in occurrences
             if o.get("status") in ("under-constrained", "unconstrained")]
    out: Dict[str, Any] = {
        "doc": entry.handle, "revision": entry.revision,
        "components": len(d.occurrences),
        "constraints": len(d.constraints),
        "dof": report.dof, "fully_constrained": (
            report.dof == 0 and not loose and bool(d.occurrences)),
        "occurrences": occurrences, "failed": failed,
        "redundant": redundant, "solver": report.solver,
        "rebuild": report_info(report)}
    broken = ops._link_trouble(entry)
    if broken:
        out["broken_links"] = broken
    if loose:
        out["free"] = {o["name"]: o["dof"] for o in occurrences
                       if o["name"] in loose}
    inter = None
    if interference:
        inter = find_interference(
            d, float(min_volume), float(interference_budget), start, allow,
            progress=ws.progress, cancelled=ws.should_cancel)
        out["interference"] = inter
    bits = ["%d component%s" % (len(d.occurrences),
                                "" if len(d.occurrences) == 1 else "s"),
            "%d constraint%s" % (len(d.constraints),
                                 "" if len(d.constraints) == 1 else "s"),
            "DOF %d" % report.dof
            + (" (%s)" % ", ".join("%s %d" % (k, v) for k, v in
                                   list(out.get("free", {}).items())[:4])
               if loose else "")]
    bits.append("%d failed" % len(failed) if failed else "0 failed")
    if redundant:
        bits.append("%d redundant" % len(redundant))
    if inter is not None:
        bits.append("%d interference%s" % (
            inter["count"], "" if inter["count"] == 1 else "s"))
        if inter.get("threads"):
            bits.append("%d screwed in" % inter["threads"]["count"])
    if broken:
        bits.append("%d broken parameter link%s: %s" % (
            len(broken), "" if len(broken) == 1 else "s", broken[0]))
    if inter is not None and inter.get("not_tested"):
        bits.append("INCOMPLETE: %d pairs not tested, next start=%d"
                    % (inter["not_tested"], inter["next_start"]))
    if inter is not None and inter.get("failed"):
        bits.append("%d pairs could not be tested" % len(inter["failed"]))
    out["ok"] = (report.ok and not failed and not broken
                 and (inter is None
                      or (inter["count"] == 0 and inter["complete"]
                          and not inter.get("failed"))))
    if reviews:
        from ..core import asmcheck
        out["reviews"] = {}
        for name in dict.fromkeys(reviews):
            try:
                result = asmcheck.CHECKS[name](d).to_dict()
            except Exception as exc:  # retain completed checks on a partial failure
                out["reviews"][name] = {"error": str(exc)}
                out["ok"] = False
                bits.append("%s incomplete" % name)
                continue
            out["reviews"][name] = result
            warnings = sum(f["level"] == "warning" for f in result["findings"])
            bits.append("%s: %d faults, %d warnings" % (
                name, result["faults"], warnings))
            if result["faults"]:
                out["ok"] = False
    out["summary"] = "%s | %s" % ("ok" if out["ok"] else "attention",
                                  " | ".join(bits))
    return out


# ---------------------------------------------------------------- bom


def _line(path: str, library, qty: int, label: str) -> Dict[str, Any]:
    document = core_bom._open(path, library) if path else None
    name = os.path.splitext(os.path.basename(path or label))[0]
    pn = core_bom._property(document, "part_number", "")
    material = core_bom._property(document, "material", "") or str(
        getattr(document, "material", "") or "")
    each = core_bom.mass_grams(path, library) if path else None
    line: Dict[str, Any] = {
        "name": name, "qty": qty, "part_number": pn or name,
        "description": core_bom._property(document, "description", ""),
        "material": material,
        "mass_g": None if each is None else _num(each, 3),
        "mass_total_g": None if each is None else _num(each * qty, 3),
        "file": os.path.basename(path or ""),
        "kind": ("assembly" if path and fileformat.is_assembly(path)
                 else "part"),
        "_own": {k: str(v) for k, v in (getattr(
            document, "properties", None) or {}).items()
            if v not in (None, "")}}
    if not pn:
        line["no_part_number"] = True
    return line


def _collect(d: AssemblyDocument, library, out: Dict[str, Dict[str, Any]],
             order: List[str], names: Dict[str, List[str]], multiplier: int,
             depth: int, structured: bool, trail: str = "") -> List[Dict]:
    """Group one assembly's occurrences by file. Flat: parts only, the
    sub-assemblies opened and counted through; structured: one line per
    file with the sub-assembly's own lines as ``children``."""
    rows: Dict[str, Dict[str, Any]] = {}
    sequence: List[str] = []
    for o in d.occurrences:
        if o.suppressed or o.reference:
            continue
        path = d.component_path(o) or ""
        key = (core_bom.part_key(path) if path else "") or o.name
        sub = bool(path) and fileformat.is_assembly(path)
        if sub and depth < 6 and not structured:
            try:
                from ..core.assembly import open_any
                inner = open_any(path)
                _collect(inner, library, out, order, names, multiplier,
                         depth + 1, False, trail + o.name + "/")
                continue
            except Exception:                              # noqa: BLE001
                pass
        if key in rows:
            rows[key]["qty"] += 1
            rows[key]["occurrences"].append(trail + o.name)
            continue
        rows[key] = {"path": path, "qty": 1, "label": o.label,
                     "occurrences": [trail + o.name], "sub": sub}
        sequence.append(key)
    result: List[Dict[str, Any]] = []
    for key in sequence:
        r = rows[key]
        if structured:
            line = _line(r["path"], library, r["qty"], r["label"])
            line["occurrences"] = r["occurrences"]
            if r["sub"] and depth < 6:
                try:
                    from ..core.assembly import open_any
                    inner = open_any(r["path"])
                    line["children"] = _collect(
                        inner, library, out, order, names, 1, depth + 1,
                        True)
                except Exception:                          # noqa: BLE001
                    line["children"] = []
            result.append(line)
        else:
            total = r["qty"] * multiplier
            if key in out:
                out[key]["qty"] += total
                names[key].extend(r["occurrences"])
            else:
                out[key] = _line(r["path"], library, total, r["label"])
                names[key] = list(r["occurrences"])
                order.append(key)
    return result


@op
def bom(ws: Workspace, doc: str = "", structure: str = "both",
        props: Optional[List[str]] = None) -> Dict[str, Any]:
    """The bill of materials: flat (every part, counted through
    sub-assemblies) and structured (one line per file, a sub-assembly's
    parts under it), with quantities, part numbers, materials and mass."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    if structure not in ("flat", "structured", "both"):
        raise BridgeError("BAD_VALUE", "structure is flat, structured or "
                          "both")
    if d.occurrences and not any(o.shape is not None for o in d.occurrences):
        d.rebuild()
    from ..core import bom as core_bom
    core_bom.weigh_together(d.shape)
    out: Dict[str, Any] = {"doc": entry.handle, "revision": entry.revision}
    flat_map: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    names: Dict[str, List[str]] = {}
    _collect(d, d.library, flat_map, order, names, 1, 0, False)
    flat = []
    for n, key in enumerate(order, 1):
        line = flat_map[key]
        if line["mass_g"] is not None:
            line["mass_total_g"] = _num(line["mass_g"] * line["qty"], 3)
        line["item"] = n
        line["occurrences"] = names[key]
        flat.append(line)
    if structure in ("flat", "both"):
        out["flat"] = flat
    if structure in ("structured", "both"):
        tree_rows = _collect(d, d.library, {}, [], {}, 1, 0, True)
        for n, line in enumerate(tree_rows, 1):
            line["item"] = n
        out["structured"] = tree_rows
    if props:
        # the parts' own properties, the ones asked for or every one
        def own(rows):
            for line in rows:
                held = dict(line.pop("_own", None) or {})
                line["properties"] = held if "*" in props else {
                    k: held.get(k, "") for k in props}
                own(line.get("children") or [])
        own(flat)
        own(out.get("structured") or [])
    else:
        def drop(rows):
            for line in rows:
                line.pop("_own", None)
                drop(line.get("children") or [])
        drop(flat)
        drop(out.get("structured") or [])
    parts = sum(line["qty"] for line in flat)
    known = [line for line in flat if line["mass_total_g"] is not None]
    total = sum(line["mass_total_g"] for line in known)
    out["totals"] = {"line_items": len(flat), "parts": parts,
                     "mass_g": _num(total, 3),
                     "mass_kg": _num(total / 1000.0, 4)}
    warns = []
    unknown = [line["name"] for line in flat
               if line["mass_total_g"] is None]
    if unknown:
        warns.append("mass unknown for %s (no body or unreadable file); "
                     "the total leaves them out" % ", ".join(unknown))
    nopn = [line["name"] for line in flat if line.get("no_part_number")]
    if nopn:
        warns.append("no Part Number property on %s: the file name is "
                     "used (properties(props={\"Part Number\": ...}) on "
                     "the part sets it)" % ", ".join(nopn[:8]))
    generic = [line["name"] for line in flat
               if line["material"] in ("", "Generic")]
    if generic:
        warns.append("material is Generic or unset on %s, so their mass "
                     "uses a default density" % ", ".join(generic[:8]))
    if warns:
        out["warnings"] = warns
    out["summary"] = "%d line item%s | %d part%s | %.3f kg" % (
        len(flat), "" if len(flat) == 1 else "s", parts,
        "" if parts == 1 else "s", total / 1000.0)
    return out


# ---------------------------------------------------------------- assemble

ASSEMBLE_STEPS = ("place_component", "constrain", "create_component")


@op
def assemble(ws: Workspace, steps: List[Dict[str, Any]], doc: str = "",
             dry_run: bool = False,
             expected_revision: Optional[int] = None) -> Dict[str, Any]:
    """Many placements and constraints as one change: every step or none,
    one undo step, one answer. Each step is {"place_component": {...}} or
    {"constrain": {...}} (or create_component) with that tool's own
    arguments; the assembly is the same for all of them."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    ops._check_revision(entry, expected_revision)
    if not isinstance(steps, list) or not steps:
        raise BridgeError("BAD_VALUE", "steps must be a non-empty list")
    before_state = d.snapshot()
    undo_depth = len(d._undo)
    revision = entry.revision
    answers = []
    try:
        for i, step in enumerate(steps):
            if not isinstance(step, dict) or len(step) != 1:
                raise BridgeError("BAD_VALUE", "step %d is not one "
                                  "{tool: {arguments}}" % i)
            (tool, args), = step.items()
            if tool not in ASSEMBLE_STEPS:
                raise BridgeError("BAD_VALUE", "step %d: %r is not one of "
                                  "%s" % (i, tool, ", ".join(ASSEMBLE_STEPS)))
            args = dict(args or {})
            args["doc"] = entry.handle
            args.pop("expected_revision", None)
            try:
                got = ops.OPS[tool](ws, **args)
            except BridgeError as exc:
                raise BridgeError(
                    exc.kind, "step %d (%s): %s" % (i, tool, exc.message),
                    exc.hints + ["Nothing of the steps was kept: fix that "
                                 "step and send them all again."],
                    **exc.extra)
            answers.append({"step": i, "tool": tool,
                            "summary": got.get("summary", "")})
    except Exception:
        d.load_dict(json.loads(before_state))
        del d._undo[undo_depth:]
        d.rebuild()
        entry.revision = revision       # nothing of it was kept
        raise
    if dry_run:
        d.load_dict(json.loads(before_state))
        del d._undo[undo_depth:]
        d.rebuild()
        entry.revision = revision
    else:
        # the steps' own undo steps folded into one
        del d._undo[undo_depth:]
        d._undo.append(before_state)
        d._redo.clear()
        d.modified = True
        entry.touch()
    report = d.last_report
    if len(answers) > 12:
        # a long batch says what was done, and how it all stands, once
        for row in answers:
            row["summary"] = row["summary"].split(" | ")[0]
    return {"doc": entry.handle, "revision": entry.revision,
            "dry_run": bool(dry_run), "steps": answers,
            "summary": "%s %d step%s | %s | %s" % (
                "would do" if dry_run else "did", len(answers),
                "" if len(answers) == 1 else "s", _counts(d),
                getattr(report, "solver", "") or "placed")}
