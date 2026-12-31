"""The feature tree as ops: the one format every route writes and reads.

An op is a feature's ``to_dict()`` with three changes, so an agent can
write it and a person can read it: the feature's own id is replaced by an
``id`` the op chooses (``"s1"``), other features are referred to as
``"$s1"`` (or by name), and fields left at their default are left out.
``read_ir`` returns a part in exactly this form and ``build`` takes it
back, so a part read from one document builds the same part in another.

The schema of every op is **generated** here from ``FEATURE_TYPES`` and
each type's ``field_dict()``: a feature type added to the core reaches the
agent with no code in this package. A field's kind is worked out from its
default value and from ``core.modelparams.EXPRESSION_ATTRS``; a few
hand-written conveniences (a sketch's entities and dimensions, an
extrude's ``sketch`` and region picking, a fillet's edge query) sit on top
and are listed in the schema as such.
"""

from __future__ import annotations

import dataclasses
import json
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional

from ..core.features import FEATURE_TYPES, Feature
from ..core.modelparams import EXPRESSION_ATTRS
from ..core.naming import RefSet, ShapeRef
from ..core.sketch import Sketch

BASE_KEYS = ("op", "id", "name", "suppressed", "comments", "solids",
             "param_names")
FEATURE_LISTS = ("parents", "sections")

DESCRIPTIONS = {
    "sketch": "A 2D sketch on a plane or a flat face: entities, "
              "constraints and dimensions, solved by the core solver.",
    "extrude": "A sketch's regions pushed along the sketch normal: join, "
               "cut, intersect or a new solid. New walls and fits use "
               "thin_version 2. Unversioned read_ir recipes with named "
               "parameters or stored sketches retain 1. Set thin_version "
               "explicitly to 1 in old handwritten scripts to keep their geometry.",
    "revolve": "A sketch's regions turned about an axis: extent angle "
               "(one way), symmetric (half each way) or asymmetric (angle "
               "one way, angle2 the other).",
    "ucs": "A coordinate system of its own (Inventor's UCS): refs are up to "
           "three picks, the origin, where X goes and the side of Y (each a "
           "sketch point \"$s1.p2\", a corner's @V handle, a work point "
           "or, for X and Y, an edge or axis), then moved by origin "
           "and turned by rx, ry, rz. Used as \"$id.XY\" (or XZ, YZ) where "
           "a plane goes, \"$id.X\" where an axis does; export(frame=its "
           "name) writes the file in it.",
    "coil": "A sketch's region wound round an axis: a spring or a thread "
            "(method pitch_turns, turns_height or pitch_height, with "
            "pitch, turns, height, taper, left_hand), or a flat spiral "
            "(method spiral: pitch is how far it moves out each turn).",
    "primitive": "A box, cylinder, sphere, cone or torus.",
    "shaft": "A turned shaft along an origin axis from its steps: "
             "sections [{\"d\": 10, \"length\": 20}, {\"bearing\": "
             "\"6001\", \"fit\": 0, \"count\": 1}, ...], a bearing step "
             "taking its bore and width; chamfer on both ends, an optional "
             "bore through the middle. A section may add \"flat\": depth (a D "
             "flat its full length), \"keyway\": [width, depth], or "
             "\"groove\": [width, depth, at] (a circlip groove, at from "
             "the section's start, its far end by default).",
    "thread": "A thread on round faces (refs), shaft or hole: pitch, "
              "diameter (its nominal size, from the face if 0), "
              "left_hand. Cosmetic unless modelled: true, which cuts it "
              "for real to print; profile iso (60 degrees) or printable "
              "(45 degree flanks), clearance opens it (0.2 to 0.4).",
    "plain_threads": "Modelled threads of an import made plain round "
                     "again. Made by parametrize(threads=true), not by hand.",
    "bed_split": "Cut a part too big for `printer` (Bambu A1 mini, "
                 "Bambu A1, Kobra 3 Max) into pieces that fit, `up` the "
                 "way it prints; connector pins puts pin holes at each "
                 "cut and the pins as bodies (pin_diameter, pin_depth, "
                 "clearance).",
    "lightening": "Windows through a plate (refs: one flat face): "
                  "pattern square or triangle, cell, web, margin round "
                  "the edge and holes, corner radius, depth 0 = through. "
                  "Webs under 0.8 mm are refused.",
    "sketch3d": "Curves in space (3D Sketch), to sweep along: curves [{"
                "\"line\": [points], \"bend\": radius at every corner, "
                "\"closed\"}, {\"spline\": [points], \"smooth\": its ends "
                "leave what they touch without a corner}, {\"arc\": "
                "[start, on the way, end]}, {\"helix\": {start, axis, "
                "pitch, turns, taper, left}}, {\"include\": an edge or "
                "\"$s1.l1\"}, {\"meet\": [face or plane, face or plane]}, "
                "{\"project\": \"$s1.c1\", \"onto\": face, \"far\"}]. A "
                "point is [x, y, z], {\"by\": [dx, dy, dz]} from the one "
                "before, or {\"at\": \"$s1.p1\" or a corner, \"plus\": "
                "[..]}. Sweep a sketch along it with path_id; its profile "
                "plane: workplane mode line_point, refs [\"$run.start\", "
                "\"$run.start.point\"].",
    "bend_part": "Inventor's Bend Part: the solid past a sketched line "
                 "goes round a bend (not sheet metal: use fold there). "
                 "line: the sketch line, or none when it is the only one; "
                 "kind radius_angle, radius_arc or arc_angle says which "
                 "two of radius, angle and arc (length) count; side of the "
                 "line right, left or both, up the sketch seen from its "
                 "front; reverse bends away from the front. What lies on "
                 "the sketch's plane keeps its length, and radius is at "
                 "that plane.",
    "surface_patch": "A surface over a closed loop of edges (edges: "
                     "handles, or {\"edges\": query}); condition contact, "
                     "tangent or smooth to the faces round it. Tangent "
                     "cannot follow walls that meet at a sharp corner.",
    "surface_stitch": "Surfaces (by name) made one, and a solid once no "
                      "edge is open; tolerance is the widest gap closed, "
                      "0.05 after a tangent patch.",
    "convert_mesh": "Convert Mesh: the round holes and posts of an imported "
                    "STL, OBJ or 3MF made truly round, after its import op "
                    "(as a solid, not mesh_only). With recognition 1, a "
                    "regular ring of 12 corners or more within tolerance "
                    "(default 0.01 mm) can become a cylinder even on a "
                    "rotated part. A straight bore can include a verified "
                    "chamfer or countersink. Uncertain shapes keep their "
                    "facets. An unknown recognition number leaves the mesh "
                    "unchanged and reports an error. notes says how many "
                    "were made round.",
    "surface_ruled": "A strip straight out from edges by distance: kind "
                     "normal or tangent to the face beside them, or along "
                     "axis (kind vector); angle leans it, flip turns it.",
    "surface_trim": "A surface (surface: its name) cut at tool_name, a "
                    "plane or another surface; flip keeps the other side.",
    "surface_extend": "A surface run on past its open edges by distance, or "
                      "extent to with tool_name, a plane or surface.",
    "surface_thicken": "surfaces by name, or faces, given a thickness "
                       "(distance; side out, in or both) as a solid, or "
                       "output surface: copied at that distance.",
    "surface_sculpt": "The space surfaces shut in, with the solid if there "
                      "is one: operation join, new, or cut (flip for the "
                      "other side). Uses the surfaces up.",
    "replace_face": "faces of a solid given up for tool_name, a plane or a "
                    "surface that reaches right across.",
    "surface_open": "faces taken off, the gap left: a solid becomes a "
                    "surface.",
    "repair_body": "Broken faces and gaps up to tolerance mended, on every "
                   "body or the solids named.",
    "twist": "A solid turned about an axis (X, Y, Z, a work axis, or "
             "axis_ref) by angle over its whole length, more than 360 "
             "too; whole false: only length from start, the rest carried "
             "round. A round bore about the axis stays as it is.",
    "face_pattern": "Cells over a face, flat or curved (refs: the face): "
                    "pattern hex, voronoi (seed), square, diamond, "
                    "triangle, circle or slot; mode through (the wall "
                    "behind it), recess, raise or ribs (the webs raised), "
                    "depth for those three; cell across flats, web between, "
                    "margin from the edges, corner radius (slower on a "
                    "curve), angle (not round a whole tube), partial "
                    "false: whole cells only.",
    "boss": "Screw posts at a sketch's points: outer, hole, height, "
            "hole_depth (0 = all), ribs gussets with rib_thickness and "
            "rib_length; flip builds the other way.",
    "snap_fit": "Cantilever hooks at a sketch's points: length, "
                "thickness, width, hook (how far the catch sticks out), "
                "angle (0 catches toward the sketch's X); style hook, or "
                "nub for a tongue with a round nub that clicks into a "
                "dimple.",
    "grill": "Vent slots through a sketch region: slot, web, margin, "
             "angle; pattern staggered (with length) is a living hinge "
             "through a thin plate. It cuts every wall in line with the "
             "region, the far one too: solids limits it to some bodies, and "
             "face_pattern goes through one wall only.",
    "tab_slot": "Tabs or slots along a sketch's lines: kind tab or slot, "
                "count per line, width, height (the other plate), thickness "
                "(this plate), clearance (slots).",
    "tbolt_pocket": "At a sketch's points: the bolt's hole (bolt) and a "
                    "pocket for its head or nut (head, head_height) depth "
                    "under the face, open sideways by open toward angle.",
    "dovetail": "Along a sketch's lines: kind tongue or groove, width at "
                "the root, height, angle, clearance (grooves).",
    "finger_joint": "Box joint fingers along a sketch's lines: side a or b "
                    "(the two plates), count, height, thickness, clearance.",
    "rib": "A rib along a sketch's lines, thickness, height 0 = down to the "
           "next face; extend runs its ends to the walls. way parallel: the "
           "sketch is drawn from the side, and the rib fills what is between "
           "its line and the part.",
    "rest": "A flat landing over a sketch region: kind raise or recess, "
            "height, draft.",
    "twist_lock": "A bayonet at a sketch point: kind spigot (lugs) or "
                  "socket (bore and L slots), diameter, lugs, lug_width, "
                  "lug_height, lug_thickness, at, turn, clearance.",
    "lip": "Lip and groove on a shelled case's rim (refs: the rim face): "
           "kind lip or groove, height, clearance.",
    "hinge": "A print-in-place hinge along X from origin: length, "
             "knuckles (odd), diameter, pin, leaf, thickness, clearance; "
             "two new bodies that turn on each other.",
    "coupon": "A calibration coupon, a body of its own: kind hole or "
              "peg, nominal, start (off nominal), step, count; each "
              "labelled with its offset.",
    "teardrop": "Round holes lying on their side made printable: a 45 "
                "degree point over each for the print's `up` (+Z, -Y ...); "
                "every such hole unless faces are picked in refs; truncate "
                "stops the point level with the hole's top.",
    "fillet": "Rounded edges.",
    "chamfer": "Bevelled edges.",
    "shell": "The solid hollowed to a wall thickness, open where faces "
             "are picked.",
    "core_cavity": "A mould's core and cavity as two solids about the part: "
                   "the block is the part's box plus side, above and below, "
                   "opening square to plane (the cavity the way it faces, "
                   "flip the other way) along the part's own flat parting "
                   "line, or parting, a plane or surface by name; holes "
                   "right through are closed, shrinkage is in percent, "
                   "opening draws the halves apart, keep leaves the part.",
    "face_draft": "Faces leaned by angle so a moulded part comes out: mode "
                  "plane turns the faces where plane (or plane_ref, a flat "
                  "face) crosses them, mode edge turns those beside the "
                  "edges about them; pulled along the plane's normal, flip "
                  "the other way, material taken away that way; both leans "
                  "away from the plane on each side of it, angle2 the far "
                  "side's own.",
    "mirror": "Features (parents) or, without parents, the whole body "
              "mirrored about a plane and joined to itself.",
}

NOTES = {
    "operation": "join | cut | intersect | new; extrude, revolve, sweep, "
                 "loft and coil also take surface (the sides, no ends; "
                 "extrude and revolve then take an open line too)",
    "extent": "distance | symmetric (half of it to each side) | "
              "through_all | asymmetric | to_plane "
              "| to_next | from_to",
    "hole_type": "simple | counterbore | countersink | spotface (as a "
                 "counterbore, with `depth` measured from its floor) | "
                 "bearing (a seat "
                 "for `bearing`, e.g. \"6805\", sized from its table; "
                 "`bearing_count` side by side, `fit` added to its outside "
                 "diameter, `lead_in` a chamfer at its mouth; through "
                 "leaves a shoulder on the outer ring) | clearance | "
                 "tapped | forming | insert | nut (sized from `size`, "
                 "e.g. \"M3\": `screw_fit` close/normal/loose, `process` "
                 "print adds 0.2 to clearance and nut pockets; insert is "
                 "a heat set insert pocket, nut a hex pocket, both over a "
                 "clearance bore) ; `bridge_layer` (e.g. 0.2) leaves one "
                 "layer across the bore under a counterbore, insert or nut; "
                 "`thread_depth` how deep a tapped hole's thread goes, "
                 "blank for the whole hole: drawings then call it "
                 "M8x1.25 DEPTH 12 (Ø6.8 DEPTH 16); `tip` the angle of the "
                 "drill's point below a blind hole's depth, e.g. 118; "
                 "blank leaves its floor flat",
    "mode": "depends on the type; see the type's own docs",
    "normal": "for a workplane of mode placed: the way it faces",
    "xdir": "for a workplane of mode placed: the way its X runs",
    "plane": "an origin plane (XY, XZ, YZ) or a work plane by name",
    "axis": "an origin axis (X, Y, Z) or a work axis by name; revolve "
            "also takes a sketch line as \"$s1.l1\"; X or Y that is not in "
            "the revolve's sketch plane means the sketch's own X or Y",
    "body_name": "the name the new solid gets",
    "query": "an edge query, run again on every rebuild",
    "closed": "true (default) caps the ends and gives a solid; false gives "
              "an open surface, which cannot join, cut or intersect",
    "ruled": "true joins matching sections with straight lines (a tapered "
             "wing); false blends smoothly",
}

# hand-written conveniences, by type; each value is a JSON schema
SUGAR: Dict[str, Dict[str, Any]] = {
    "sketch": {
        "plane": {"description": "XY, XZ or YZ; a work plane by name or "
                  "$id; or a flat face: \"$e1.end\", \"$e1.start\", or "
                  "{\"faces\": face query}; or any plane by numbers or "
                  "expressions, {\"origin\": [x,y,z], \"normal\": [x,y,z], "
                  "\"x\": [x,y,z]}, which makes its work plane"},
        "entities": {"type": "array", "description":
                     "rect, circle, arc, line, polyline, point, polygon, "
                     "spline ([[x,y],..]; closed true = smooth all round, "
                     "\"line\" = shut by a straight line), ellipse "
                     "({center, rx, ry, rotation}), text ({text, at, "
                     "size, font, bold, italic, angle}: emboss or engrave "
                     "the sketch to put it on a part); "
                     "each may have an id to name it"},
        "constraints": {"type": "array", "description":
                        "e.g. {\"perpendicular\": [\"l1\", \"l2\"]}"},
        "dimensions": {"type": "array", "description":
                       "e.g. {\"distance\": [\"origin\", \"c1.center\"], "
                       "\"value\": \"w/2\"}"},
        "auto_constrain": {"type": "boolean", "default": True,
                           "description": "horizontal and vertical on "
                           "lines drawn exactly so"},
        "images": {"type": "array", "description":
                   "pictures to trace over (Insert Image): {file "
                   "(absolute path), at [x, y], width mm, angle?, "
                   "transparency? 0 solid to 1 invisible}"},
    },
    "fillet": {"edges": {"description": "\"all\", an edge query, or a "
                         "list of queries"}},
    "chamfer": {"edges": {"description": "\"all\", an edge query, or a "
                          "list of queries"}},
    "decal": {"image": {"type": "string", "description":
                        "the picture: the path of a PNG or JPG"},
              "image_path": {"type": "string", "description":
                             "the same as image"}},
}
SKETCH_ALIAS = {"sketch": {"type": ["string", "integer"],
                           "description": "the sketch: $id or its name "
                           "(sets sketch_id)"}}


# the words an option takes, for those a feature would otherwise read as its
# default without a word: "engraved" raised the text it was to cut
CHOICES: Dict[str, Dict[str, Any]] = {
    "emboss": {"mode": ("emboss", "engrave")},
    "rib": {"way": ("normal", "parallel")},
    # a word it did not know was taken as the plain distance, or as the
    # other kind of pattern, and answered ok: "through" cut a blind pocket
    "extrude": {"extent": ("distance", "symmetric", "through_all",
                           "asymmetric", "to_plane", "to_next", "from_to"),
                "thin_side": ("one", "other", "middle")},
    "pattern": {"mode": ("rectangular", "circular"),
                "of": ("features", "bodies")},
    "mirror": {"scope": ("body", "features")},
    "split": {"mode": ("solid", "faces"), "keep": ("both", "front", "back")},
    "workplane": {"mode": ("offset", "placed", "two_lines", "three_points",
                           "line_point", "line_plane")
                  + FEATURE_TYPES["workplane"].FRAME_MODES},
    "revolve": {"extent": ("angle", "symmetric", "asymmetric", "to",
                           "to_next")},
    "sweep": {"orientation": ("follow", "parallel")},
    "hole": {"hole_type": ("simple", "counterbore", "countersink",
                           "spotface", "bearing",
                           "clearance", "tapped", "forming", "insert", "nut"),
             "screw_fit": ("close", "normal", "loose"),
             "process": ("auto", "print", "machine")},
    "flange": {"position": ("inside", "adjacent"),
               "relief": ("trim", "round", "square", "tear")},
    "corner_seam": {"relief": ("trim", "round", "square", "tear")},
    "hem": {"kind": ("single", "double", "teardrop", "rolled")},
    "contour_flange": {"direction": ("positive", "negative", "symmetric")},
    "lip": {"kind": ("lip", "groove")},
    "snap_fit": {"style": ("hook", "nub")},
    "knurl": {"pattern": ("diamond", "straight")},
    "grill": {"pattern": ("slots", "staggered")},
    "face_pattern": {"pattern": ("hex", "voronoi", "square", "diamond",
                                 "triangle", "circle", "slot"),
                     "mode": ("through", "recess", "raise", "ribs")},
    "lightening": {"pattern": ("square", "triangle", "hex")},
    "bed_split": {"connector": ("pins", "none")},
    "tab_slot": {"kind": ("tab", "slot")},
    "dovetail": {"kind": ("tongue", "groove")},
    "finger_joint": {"side": ("a", "b")},
    "rest": {"kind": ("raise", "recess")},
    "twist_lock": {"kind": ("spigot", "socket")},
    "coupon": {"kind": ("hole", "peg")},
    "thread": {"profile": ("iso", "printable")},
    "face_draft": {"mode": ("plane", "edge")},
    "shell": {"direction": ("inside", "outside", "both")},
    "surface_patch": {"condition": ("contact", "tangent", "smooth")},
    "surface_ruled": {"kind": ("normal", "tangent", "vector")},
    "surface_extend": {"extent": ("distance", "to")},
    "surface_thicken": {"side": ("out", "in", "both"),
                        "output": ("solid", "surface"),
                        "operation": ("join", "cut", "new")},
    "surface_sculpt": {"operation": ("join", "cut", "new")},
    "coil": {"method": ("pitch_turns", "turns_height", "pitch_height",
                        "spiral")},
}


def _is_number_text(value: Any) -> bool:
    try:
        float(value)
        return isinstance(value, str)
    except (TypeError, ValueError):
        return False


@lru_cache(maxsize=None)
def kinds(type_name: str) -> Dict[str, str]:
    """Field name -> what it holds, for one feature type."""
    cls = FEATURE_TYPES[type_name]
    inst = cls()
    fields = dict(inst.field_dict())
    base = {f.name for f in dataclasses.fields(Feature)}
    for f in dataclasses.fields(cls):
        if f.name not in fields and f.name not in base \
                and not f.name.startswith("_"):
            fields[f.name] = getattr(inst, f.name)
    exprs = set(EXPRESSION_ATTRS.get(type_name, ()))
    declared = {f.name: f for f in dataclasses.fields(cls)}
    out: Dict[str, str] = {}
    for name, default in fields.items():
        attr = getattr(inst, name, default)
        if name in ("solids", "marks", "solved", "names") \
                or (type_name, name) == ("convert_mesh", "done"):
            continue                                # found by building
        if name in declared and not declared[name].compare:
            continue        # what a build works out, for the view only
        if name == "profiles":
            out[name] = "profiles"
        elif isinstance(attr, Sketch):
            out[name] = "sketch"
        elif isinstance(attr, RefSet):
            out[name] = "refs"
        elif isinstance(attr, ShapeRef) or (
                attr is None and "ShapeRef" in str(
                    next(f.type for f in dataclasses.fields(cls)
                         if f.name == name))):
            out[name] = "shaperef"
        elif name in FEATURE_LISTS and type_name != "shaft":
            out[name] = "features"
        elif name.endswith("_id") and isinstance(attr, int):
            out[name] = "feature"
        elif isinstance(attr, bool):
            out[name] = "bool"
        elif isinstance(attr, int):
            out[name] = "int"
        elif isinstance(attr, float):
            out[name] = "number"
        elif isinstance(attr, str):
            out[name] = "expr" if (name in exprs or _is_number_text(attr)) \
                else "text"
        elif isinstance(attr, tuple) and all(_is_number_text(v)
                                             for v in attr):
            out[name] = "exprs"
        else:
            out[name] = "json"
    return out


def defaults(type_name: str) -> Dict[str, Any]:
    inst = FEATURE_TYPES[type_name]()
    d = inst.to_dict()
    # Plain extrusions omit this on disk. Absence means legacy to the
    # file reader, but a new bridge operation uses today's algorithm.
    if type_name == "extrude":
        d["thin_version"] = inst.thin_version
    for k in ("id", "name", "type", "suppressed"):
        d.pop(k, None)
    return d


_JSON = {
    "expr": {"type": ["number", "string"],
             "description": "mm or degrees, or an expression"},
    "text": {"type": "string"},
    "bool": {"type": "boolean"},
    "int": {"type": "integer"},
    "number": {"type": "number"},
    "feature": {"type": ["string", "integer"],
                "description": "a feature: \"$id\" of an earlier op, or a "
                "feature name"},
    "features": {"type": "array", "items": {"type": ["string", "integer"]},
                 "description": "features, each \"$id\" or a name"},
    "profiles": {"description": "regions of a sketch: \"outer\" (default: "
                 "circles inside an outline become holes), \"all\", "
                 "\"largest\", \"smallest\", a list of region indices "
                 "(largest first), \"$s1.region[0]\", or stored "
                 "[sketch, u, v] triples"},
    "refs": {"description": "faces or edges: \"$e1.end\", "
             "{\"faces\": face query}, {\"edges\": edge query}, a list "
             "of these, or stored references as read_ir returns them"},
    "shaperef": {"description": "one face or edge, as for refs"},
    "sketch": {"type": "object",
               "description": "a stored sketch, as read_ir returns it"},
    "exprs": {"type": "array", "items": {"type": ["number", "string"]}},
    "json": {},
}


@lru_cache(maxsize=None)
def schema(type_name: str) -> Dict[str, Any]:
    """The JSON schema of one op."""
    from ..core.features import PRIMITIVE_SIZES
    if type_name not in FEATURE_TYPES:
        raise KeyError(type_name)
    cls = FEATURE_TYPES[type_name]
    doc = (cls.__doc__ or "").strip()
    if doc.startswith(cls.__name__ + "("):
        doc = ""
    description = DESCRIPTIONS.get(type_name) or \
        " ".join(doc.split("\n\n")[0].split())
    dflt = defaults(type_name)
    props: Dict[str, Any] = {
        "op": {"const": type_name},
        "id": {"type": "string",
               "description": "a name for later ops: \"$<id>\""},
        "name": {"type": "string", "description": "the feature's name in "
                 "the tree"},
        "suppressed": {"type": "boolean"},
        "suppress_if": {"type": "string", "description": "a condition on "
                        "the parameters, \"w < 100\": while it holds the "
                        "feature is left out"},
        "why": {"type": "string", "description": "what the feature is for, "
                "in a sentence; kept with it and shown in the tree"},
        "comments": {"type": "object", "description": "field -> a comment, "
                     "shown in the Parameters table"},
        "solids": {"type": "array", "items": {"type": "string"},
                   "description": "the solids it works on, by name; empty: "
                   "the one its material meets"},
        "param_names": {"type": "object", "description": "field -> the "
                        "model parameter name (d7...), kept by read_ir"},
    }
    for name, kind in kinds(type_name).items():
        p = dict(_JSON[kind])
        if name in NOTES:
            p["description"] = (p.get("description", "") + "; "
                                + NOTES[name]).lstrip("; ")
        if type_name == "primitive" and name in "abc":
            p["description"] += "; " + ", ".join(
                "%s: %s" % (k, s.get(name, "not used"))
                for k, s in PRIMITIVE_SIZES.items())
        elif type_name == "primitive" and name == "kind":
            p["enum"] = list(PRIMITIVE_SIZES)
        if name in dflt and kind not in ("sketch",):
            p["default"] = dflt[name]
        props[name] = p
    sugar = dict(SUGAR.get(type_name, {}))
    if "sketch_id" in props and type_name != "sketch":
        sugar.update(SKETCH_ALIAS)
    for name, p in sugar.items():
        q = dict(p)
        q["description"] = "(convenience) " + q.get("description", "")
        props[name] = q
    return {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "ic://schema/op/%s" % type_name,
            "title": type_name, "description": description,
            "type": "object", "properties": props, "required": ["op"],
            "additionalProperties": False}


def allowed_keys(type_name: str) -> List[str]:
    return list(schema(type_name)["properties"])


def index() -> List[Dict[str, Any]]:
    """Every op type, one line each."""
    out = []
    for name in FEATURE_TYPES:
        s = schema(name)
        out.append({"op": name, "uri": s["$id"],
                    "description": s["description"],
                    "fields": [k for k in s["properties"]
                               if k not in BASE_KEYS]})
    for name, text in TREE_OPS.items():
        out.append({"op": name, "uri": "ic://schema/op/%s" % name,
                    "description": text})
    return out


def step_schema(name: str) -> Dict[str, Any]:
    """The JSON schema of any op, those that work on the tree too."""
    if name not in TREE_FIELDS:
        return schema(name)
    fields, needed = TREE_FIELDS[name]
    out = schema(name) if name in FEATURE_TYPES else {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "ic://schema/op/%s" % name, "title": name, "type": "object",
        "properties": {"op": {"const": name}}, "required": ["op"] + needed,
        # edit takes the fields of the feature it changes
        "additionalProperties": name == "edit"}
    out["description"] = TREE_OPS[name]
    for key, text in fields.items():
        out["properties"].setdefault(key, {"description": text})
    return out


TREE_OPS = {
    "press_pull": '{op, face, by|to}: pull a face out of the solid by mm (in: negative), or to a value. What made the face changes: the extrusion\'s distance, the hole\'s diameter, the fillet\'s radius, the sketch dimension behind a side; the notes say which. Only when no one size moves it is a Direct Edit added',
    "properties": "{op, appearance?, material?, props?}: the part's colour "
                  "(\"#rrggbb\", an appearance by name, or \"material\"), "
                  "material and iProperties",
    "parameter": "{op, name, value, comment?, unit?, control?}: create or "
                 "change a user parameter; control puts it on the Customize "
                 "panel, where anyone changes the model: {label?, low, high, "
                 "step?} a slider, {options: [[words, value], ...]} a list, "
                 "{kind: \"switch\"} yes or no as 1 or 0, null takes it "
                 "off; {op, link: file, names? or name, of?, "
                 "prefix?}: taken from another part, assembly or CSV, "
                 "changed there and followed here ({op, name, unlink: true} "
                 "lets go)",
    "edit": "{op, feature, set: {field: value}}: change a feature's fields "
            "(any field its op takes, and name, suppressed)",
    "remove": "{op, feature, dependents?: \"refuse\"|\"remove\"}: delete a "
              "feature; refused if others use it, unless dependents is "
              "\"remove\"",
    "move": "{op, feature, before?|after?: feature, to?: index|\"end\"}: "
            "reorder the tree. Without feature it is the Move feature: "
            "{op, dx?, dy?, dz?, rx?, ry?, rz?} moves the solid",
}


# op -> ({field: what it is}, the fields it cannot do without)
TREE_FIELDS = {
    "press_pull": ({
        "face": "the face: a reference or a query, {\"faces\": {...}}",
        "by": "mm to pull it out, in: negative; by or to, not both",
        "to": "the size itself instead, a diameter for a hole",
        "name": "for the Direct Edit, where one is added",
        "id": "for the Direct Edit, where one is added"}, ["face"]),
    "properties": ({
        "appearance": "\"#rrggbb\", an appearance by name, or \"material\"",
        "material": "a material by name",
        "props": "{name: text}, the iProperties"}, []),
    "parameter": ({
        "name": "the parameter", "value": "a number or an expression",
        "expression": "the same as value", "comment": "what it is for",
        "unit": "mm unless said",
        "control": "how it stands on the Customize panel, null takes it off",
        "link": "the file it is taken from", "names": "which ones of it",
        "of": "its name there", "prefix": "put before the names taken",
        "unlink": "true lets go of the file",
        "remove": "true removes it"}, []),
    "edit": ({
        "feature": "the feature to change",
        "set": "{field: value}, any field its op takes"}, ["feature"]),
    "remove": ({
        "feature": "the feature to delete",
        "dependents": "\"refuse\" (default) or \"remove\""}, ["feature"]),
    "move": ({
        "feature": "the feature to move in the tree",
        "before": "the feature it goes before",
        "after": "the feature it goes after",
        "to": "an index, or \"end\""}, []),
}


# ---------------------------------------------------------------- reading


def token_for(name: str, taken: set) -> str:
    base = re.sub(r"\W+", "_", name).strip("_") or "f"
    if base[0].isdigit():
        base = "f_" + base
    tok, n = base, 2
    while tok in taken:
        tok = "%s_%d" % (base, n)
        n += 1
    taken.add(tok)
    return tok


def to_ir(document, feature_ids: Optional[List[int]] = None,
          parameters: bool = True) -> List[Dict[str, Any]]:
    """A part's tree as build ops, defaults left out."""
    taken: set = set()
    tokens = {f.id: token_for(f.name, taken) for f in document.features}
    ops: List[Dict[str, Any]] = []
    if parameters:
        for name in document.params.names():
            p = document.params[name]
            item: Dict[str, Any] = {"op": "parameter", "name": name,
                                    "value": p.expression}
            if p.comment:
                item["comment"] = p.comment
            if getattr(p, "unit", "mm") not in ("mm", ""):
                item["unit"] = p.unit
            ops.append(item)
        if getattr(document, "appearance", ""):
            ops.append({"op": "properties",
                        "appearance": document.appearance})

    def ref(fid):
        return "$" + tokens[fid] if fid in tokens else fid

    for f in document.features:
        if feature_ids is not None and f.id not in feature_ids:
            continue
        d = f.to_dict()
        item = {"op": f.type_name, "id": tokens[f.id], "name": f.name}
        if f.suppressed:
            item["suppressed"] = True
        if f.param_comments:
            item["comments"] = dict(f.param_comments)
        if f.param_names:
            item["param_names"] = dict(f.param_names)
        if f.solids:
            item["solids"] = list(f.solids)
        if f.type_name == "extrude" and (f.thin or f.fit not in ("0", "")):
            # An old wall has no version in its file. Pin both revisions
            # in exported operations so replay cannot silently change it.
            item["thin_version"] = f.thin_version
        dflt = defaults(f.type_name)
        for name, kind in kinds(f.type_name).items():
            if name not in d:
                continue
            if f.type_name == "mirror" and name == "parents" \
                    and d.get("scope") == "body":
                continue        # left from before; named, they would count
            value = d[name]
            # Keep the algorithm explicit even if the default changes later.
            if (kind != "sketch" and name in dflt and dflt[name] == value
                    and (f.type_name, name) != ("convert_mesh", "recognition")):
                continue
            if kind == "feature":
                value = ref(value) if value else value
            elif kind == "features":
                value = [ref(v) for v in value]
            elif kind == "profiles":
                # not what bounds each: those ids are this part's own
                value = [[ref(int(p[0])), p[1], p[2]] for p in value]
            elif kind == "sketch":
                value = json.loads(json.dumps(value))
                for p in value.get("projections", []):
                    src = p.get("source") or {}
                    if isinstance(src.get("sketch"), int):
                        src["sketch"] = ref(src["sketch"])
            elif name == "refs" and f.type_name in (
                    "workplane", "workaxis", "workpoint", "ucs"):
                value = [dict(r, sketch=ref(r["sketch"])) if "sketch" in r
                         else r for r in value]
            item[name] = value
        if f.type_name == "extrude" and "distance" not in item:
            item["distance"] = d["distance"]    # asked for, default or not
        ops.append(item)
    return ops
