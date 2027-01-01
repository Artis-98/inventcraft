"""3MF out: meshes with their colours, laid out on a printer's plate.

A 3MF is a zip: ``3D/3dmodel.model`` holds the objects (points and
triangles, millimetres), a ``basematerials`` group with one colour per
material, and the build: which objects go on the plate and where.  Every
slicer reads it (Bambu Studio, PrusaSlicer, Orca, Cura) and it keeps what
an STL loses: units, names, colours and more than one part.

Bodies of different colours go in as separate objects, which a
multi-material printer maps to its filaments.

A part may carry a fourth item, its print settings (printareas): infill
and walls of its own, or that it is no plastic but an infill area or a
support blocker.  Then all the solids of a part are one object of several
volumes, and ``Metadata/model_settings.config`` says what each is, the way
Bambu Studio, OrcaSlicer and the slicers made from them write theirs.
Other slicers ignore that file, so to them an area is one more body.

An assembly (write_assembly) is an object for each component, by its name
and where it sits, a sub-assembly one made of its own.  A part placed many
times is one mesh, and every component of it points there.
"""

from __future__ import annotations

import io
import os
import zipfile
from typing import List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

import numpy as np

from . import printing

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>
"""

RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>
"""

NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


def _colour(text: Optional[str]) -> str:
    c = str(text or "#d5d6d7").strip()
    if not c.startswith("#"):
        c = "#" + c
    if len(c) == 4:
        c = "#" + "".join(ch * 2 for ch in c[1:])
    return c[:7].upper() + "FF"


def _num(v: float) -> str:
    text = "%.5f" % v
    text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


SETTINGS = "Metadata/model_settings.config"


def _groups(parts) -> List[Tuple[str, List[int]]]:
    """The parts that make one object: (its name, their places).  A part's
    settings say which in "group"; without, all are of one."""
    out: List[Tuple[str, List[int]]] = []
    for i, part in enumerate(parts):
        name = part[3].get("group", "") if len(part) > 3 else ""
        held = next((g for n, g in out if n == name), None)
        if held is None:
            out.append((name, [i]))
        else:
            held.append(i)
    # the plastic first: a slicer takes the first volume for the part
    return [(n, sorted(g, key=lambda i: bool(
        len(parts[i]) > 3 and parts[i][3].get("as")))) for n, g in out]


def has_settings(parts) -> bool:
    return any(len(p) > 3 and set(p[3]) - {"group", "face_colours"} for p in parts)


def settings_xml(parts, title: str = "Part") -> str:
    """What each volume is, for the slicer."""
    from . import printareas
    colours: List[str] = []
    for part in parts:
        if _colour(part[2]) not in colours and not (
                len(part) > 3 and part[3].get("as")):
            colours.append(_colour(part[2]))
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<config>"]

    def put(key, value, deep):
        out.append('%s<metadata key="%s" value=%s/>' % (
            " " * deep, key, quoteattr(str(value))))

    for k, (name, members) in enumerate(_groups(parts)):
        out.append(' <object id="%d">' % (len(parts) + 2 + k))
        put("name", name or title, 2)
        for i in members:
            settings = parts[i][3] if len(parts[i]) > 3 else {}
            kind = settings.get("as", "")
            out.append('  <part id="%d" subtype="%s">' % (
                i + 2, printareas.SUBTYPES[kind]))
            put("name", parts[i][0], 3)
            if not kind and len(colours) > 1:
                put("extruder", colours.index(_colour(parts[i][2])) + 1, 3)
            for key, value in printareas.slicer_keys(settings):
                put(key, value, 3)
            out.append("  </part>")
        out.append(" </object>")
    out.append("</config>")
    return "\n".join(out) + "\n"


def _head(w, title: str) -> None:
    w('<?xml version="1.0" encoding="UTF-8"?>\n')
    w('<model unit="millimeter" xml:lang="en-US" xmlns="%s">\n' % NS)
    w(' <metadata name="Application">InventCraft</metadata>\n')
    if title:
        w(' <metadata name="Title">%s</metadata>\n' % escape(title))


def _materials(w, colours: Sequence[str]) -> None:
    w('  <basematerials id="1">\n')
    for i, c in enumerate(colours):
        w('   <base name=%s displaycolor="%s"/>\n'
          % (quoteattr("Colour %d" % (i + 1)), c))
    w('  </basematerials>\n')


def _indexed(shape, deflection, palette, overrides, angle=0.3):
    numbers = [] if overrides else None
    points, tris = printing.indexed(shape, deflection, angle, face_numbers=numbers)
    if not overrides:
        return points, tris, None
    indices = {}
    for face, value in overrides.items():
        c = _colour(value)
        if c not in palette:
            palette.append(c)
        indices[face] = palette.index(c)
    return points, tris, [indices.get(n) for n in numbers]


def _mesh(w, number: int, name: str, colour: int, points, tris, paint=None) -> None:
    w('  <object id="%d" type="model" name=%s pid="1" pindex="%d">\n'
      % (number, quoteattr(name), colour))
    w('   <mesh>\n    <vertices>\n')
    for x, y, z in points:
        w('     <vertex x="%s" y="%s" z="%s"/>\n'
          % (_num(x), _num(y), _num(z)))
    w('    </vertices>\n    <triangles>\n')
    for i, (a, b, c) in enumerate(tris):
        prop = '' if paint is None or paint[i] is None else (
            ' pid="1" p1="%d"' % paint[i])
        w('     <triangle v1="%d" v2="%d" v3="%d"%s/>\n' % (a, b, c, prop))
    w('    </triangles>\n   </mesh>\n  </object>\n')


def model_xml(parts: Sequence[Tuple[str, object, Optional[str]]],
              deflection: float = 0.05, source: str = "") -> str:
    """The model file for (name, shape, colour) parts, each placed where
    it already is."""
    colours: List[str] = []
    grouped = has_settings(parts)
    parts = [tuple(p) for p in parts]
    for part in parts:
        c = _colour(part[2])
        if c not in colours:
            colours.append(c)
    out = io.StringIO()
    w = out.write
    # which file it came from, for the way back; the name only, since a
    # 3MF gets shared and a folder says whose computer it was
    _head(w, os.path.splitext(os.path.basename(source))[0])
    w(' <resources>\n')
    overrides = [p[3].get("face_colours", {}) if len(p) > 3 else {} for p in parts]
    for faces in overrides:
        for value in faces.values():
            if _colour(value) not in colours:
                colours.append(_colour(value))
    _materials(w, colours)
    for k, (name, shape, colour) in enumerate(p[:3] for p in parts):
        mesh = _indexed(shape, deflection, colours, overrides[k])
        _mesh(w, k + 2, name, colours.index(_colour(colour)), *mesh)
    build = list(range(2, len(parts) + 2))
    if grouped:
        # each part one object, made of its solids and its areas
        build = []
        for k, (_name, members) in enumerate(_groups(parts)):
            build.append(len(parts) + 2 + k)
            w('  <object id="%d" type="model">\n   <components>\n'
              % build[-1])
            for i in members:
                w('    <component objectid="%d"/>\n' % (i + 2))
            w('   </components>\n  </object>\n')
    w(' </resources>\n <build>\n')
    for number in build:
        w('  <item objectid="%d"/>\n' % number)
    w(' </build>\n</model>\n')
    return out.getvalue()


def write(path: str, parts: Sequence[Tuple[str, object, Optional[str]]],
          deflection: float = 0.05, source: str = "") -> str:
    """One 3MF of (name, shape, colour) parts, as they are placed."""
    if not parts:
        raise ValueError("nothing to write")
    model = model_xml(parts, deflection, source)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("3D/3dmodel.model", model)
        if has_settings(parts):
            z.writestr(SETTINGS, settings_xml(parts, os.path.splitext(
                os.path.basename(source or path))[0]))
    return path


def _transform(turn, move) -> str:
    """Twelve numbers as 3MF has them: a point is a row, so the turn goes
    in by its columns, and the move comes last.  More decimals than a
    point's, for what is far from its component's origin."""
    out = []
    for v in list(np.asarray(turn).T.ravel()) + list(move):
        text = ("%.9f" % v).rstrip("0").rstrip(".")
        out.append("0" if text in ("-0", "") else text)
    return " ".join(out)


def write_assembly(path: str, document, deflection: float = 0.05,
                   keep: bool = False, angle: float = 0.3,
                   up: str = "") -> str:
    """An assembly's 3MF: what its STEP has in it, by the same names and in
    the same colours, hidden and suppressed components left out of both.

    Every component is an object by its name, a sub-assembly one made of
    its own; a part placed many times is one mesh, once for each colour it
    has.  All moved together so the lowest corner is at zero, as a part's,
    or with ``keep`` where the assembly has them.  ``up``: the side of it
    that is up on the bed, all of it turned so."""
    from itertools import groupby

    from OCP.TopLoc import TopLoc_Location
    from . import glb
    colours: List[str] = []
    meshes: List[Tuple] = []        # (name, colour, points, triangles)
    held: dict = {}
    # (its names from the assembly down, its mesh, turn, move)
    placed: List[Tuple] = []
    low = []
    laid = glb._matrix(TopLoc_Location(printing.turn_to(up)))[:3, :3]
    for item in glb.drawn_items(document):
        shape, colour = item["shape"], _colour(item["look"].colour)
        names = [item["name"]]
        if item["part"].startswith(item["name"] + "/"):
            names += item["part"][len(item["name"]) + 1:].split("/")
        called = names[-1].rsplit(":", 1)[0]
        where = glb._matrix(shape.Location())
        turn, move = where[:3, :3], where[:3, 3]
        own = shape.Located(TopLoc_Location())
        if abs(np.linalg.det(turn) - 1.0) > 1e-6:
            # mirrored or scaled by its place: as it is there, since not
            # every program turns the triangles of a mirrored one round
            own, turn, move = shape, np.eye(3), np.zeros(3)
        turn, move = laid @ turn, laid @ move
        overrides = {i: look.colour for i, look in
                     getattr(item["look"], "faces", {}).items()}
        bucket = held.setdefault((hash(own), colour, called, tuple(overrides.items())), [])
        number = next((n for s, n in bucket if s.IsEqual(own)), None)
        if number is None:
            try:
                points, tris, paint = _indexed(own, deflection, colours, overrides, angle)
            except ValueError:
                continue            # no faces, so nothing a mesh can hold
            if not len(tris):
                continue
            a, b, c = (points[tris[:, i]] for i in range(3))
            if np.einsum("ij,ij->i", a, np.cross(b, c)).sum() < 0:
                tris = tris[:, ::-1]
            if colour not in colours:
                colours.append(colour)
            number = len(meshes)
            meshes.append((called, colour, points, tris, paint))
            bucket.append((own, number))
        placed.append((names, number, turn, move))
        low.append((meshes[number][2] @ turn.T + move).min(axis=0))
    if not placed:
        raise ValueError("there is nothing to export")
    out = io.StringIO()
    w = out.write
    _head(w, document.title or "Assembly")
    w(' <resources>\n')
    _materials(w, colours)
    for i, (name, colour, points, tris, paint) in enumerate(meshes):
        _mesh(w, i + 2, name, colours.index(colour), points, tris, paint)
    last = len(meshes) + 1

    def made_of(name, members) -> int:
        """The object of these components, its number."""
        nonlocal last
        last += 1
        w('  <object id="%d" type="model" name=%s>\n   <components>\n'
          % (last, quoteattr(name)))
        for number, at in members:
            w('    <component objectid="%d"%s/>\n'
              % (number, ' transform="%s"' % at if at else ""))
        w('   </components>\n  </object>\n')
        return last

    def objects(some, deep=0) -> List[int]:
        """An object for each component, those inside it written first: a
        3MF names nothing before it is there."""
        numbers = []
        for name, own in groupby(some, key=lambda p: p[0][deep]):
            own = list(own)
            alone = [p for p in own if len(p[0]) == deep + 1]
            inside = [p for p in own if len(p[0]) > deep + 1]
            members = [(n + 2, _transform(turn, move))
                       for _names, n, turn, move in alone]
            members += [(n, "") for n in objects(inside, deep + 1)]
            numbers.append(made_of(name, members))
        return numbers
    build = objects(placed)
    shift = "" if keep else ' transform="%s"' % _transform(
        np.eye(3), -np.min(low, axis=0))
    w(' </resources>\n <build>\n')
    for number in build:
        w('  <item objectid="%d"%s/>\n' % (number, shift))
    w(' </build>\n</model>\n')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("3D/3dmodel.model", out.getvalue())
    return path


def names_of(document) -> dict:
    """What each solid of a part is called in the slicer: the name it was
    given, else the feature that made it; the only one is the part."""
    bodies = [b for b in getattr(document, "bodies", ()) or () if b.valid]
    labels = getattr(document, "solid_labels", None) or {}
    order = {f.id: (i, f.name) for i, f in enumerate(
        getattr(document, "features", ()) or ())}
    out, taken = {}, set()
    for body in bodies:
        name = labels.get(body.name, "")
        if not name and hasattr(document, "solid_label"):
            shown = document.solid_label(body.name)
            name = shown if shown != body.name else ""
        if not name and len(bodies) == 1:
            name = getattr(document, "title", "") or body.name
        if not name and body.name.startswith("Solid") \
                and body.name[5:].isdigit():
            tags = getattr(document, "tags", None) or {}
            tags = tags.get(body.name) or getattr(body, "tags", None)
            made = [order[int(role.partition(":")[0])] for roles in (
                tags.tags.values() if tags else ()) for role in roles
                if int(role.partition(":")[0]) in order]
            name = min(made)[1] if made else ""
        name = name or body.name
        plain, n = name, 1
        while name in taken:
            n += 1
            name = "%s %d" % (plain, n)
        taken.add(name)
        out[body.name] = name
    return out


def pieces_of(document) -> List[Tuple]:
    """A document's solids for a 3MF, the slicer's areas among them; an
    assembly's components, each an object of its own."""
    from . import exportall
    occurrences = getattr(document, "occurrences", None)
    if occurrences is not None:
        parts = []
        for o in occurrences:
            placed = None if o.suppressed or not o.visible else o.placed()
            if placed is not None and not placed.IsNull():
                parts.append((o.label, placed,
                              getattr(o, "colour", "") or ""))
        return parts
    pieces = getattr(document, "print_pieces", None)
    if pieces is not None and getattr(document, "print_areas", None):
        found = [p for p in pieces() if p[1] is not None]
    else:
        found = exportall._parts(document)
    if getattr(document, "face_appearances", None):
        from . import facepaint
        overrides = facepaint.resolve(document)[0]
        for i, p in enumerate(found):
            if p[0] in overrides:
                colours = {k: v.colour for k, v in overrides[p[0]].items()}
                settings = dict(p[3]) if len(p) > 3 else {}
                found[i] = tuple(p[:3]) + (dict(settings, face_colours=colours),)
    names = names_of(document)
    return [(names.get(p[0], p[0]),) + tuple(p[1:]) for p in found]


def at_origin(parts: Sequence[Tuple], keep: bool = False) -> List[Tuple]:
    """The parts moved together so the plastic's corner is at zero; an area
    may stick out past it.  With ``keep`` they stay where they are modelled,
    for a plate laid out in the model."""
    from . import kernel
    if keep:
        return [tuple(p) for p in parts]
    solid = [p[1] for p in parts if not (len(p) > 3 and p[3].get("as"))] \
        or [p[1] for p in parts]
    # by the triangles that get written: a bounding box is a little larger
    # than the part, and left it hovering a few hundredths over the bed
    x, y, z = np.min([printing.lowest(s) for s in solid], axis=0).tolist()
    return [(p[0], kernel.translate(p[1], (-x, -y, -z))) + tuple(p[2:])
            for p in parts]


def write_plates(path: str, plates: Sequence[Sequence[printing.Placed]],
                 shapes: dict, ups: dict, colours: Optional[dict] = None,
                 foot: float = 0.0, deflection: float = 0.05) -> List[str]:
    """One 3MF a plate, parts laid out as packed: ``name.3mf`` for one
    plate, ``name plate 1.3mf``, ``name plate 2.3mf`` ... for more."""
    import os
    colours = colours or {}
    base, ext = os.path.splitext(path)
    ext = ext or ".3mf"
    written = []
    for i, plate in enumerate(plates):
        placed = printing.plate_shapes(plate, shapes, ups, foot)
        parts = [(name, shape, colours.get(name.rsplit(" ", 1)[0]))
                 for name, shape in placed]
        target = path if len(plates) == 1 else "%s plate %d%s" % (
            base, i + 1, ext)
        written.append(write(target, parts, deflection))
    return written


def read_counts(path: str) -> Tuple[int, int, List[str]]:
    """Objects, triangles and colours in a 3MF: for checking one."""
    import re
    with zipfile.ZipFile(path) as z:
        text = z.read("3D/3dmodel.model").decode("utf-8")
    return (len(re.findall(r"<object ", text)),
            len(re.findall(r"<triangle ", text)),
            re.findall(r'displaycolor="(#[0-9A-F]{8})"', text))
