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
    return any(len(p) > 3 and set(p[3]) - {"group"} for p in parts)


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
    w('<?xml version="1.0" encoding="UTF-8"?>\n')
    w('<model unit="millimeter" xml:lang="en-US" xmlns="%s">\n' % NS)
    w(' <metadata name="Application">InventCraft</metadata>\n')
    if source:
        # which file it came from, for the way back; the name only, since
        # a 3MF gets shared and a folder says whose computer it was
        w(' <metadata name="Title">%s</metadata>\n' % escape(
            os.path.splitext(os.path.basename(source))[0]))
    w(' <resources>\n')
    w('  <basematerials id="1">\n')
    for i, c in enumerate(colours):
        w('   <base name=%s displaycolor="%s"/>\n'
          % (quoteattr("Colour %d" % (i + 1)), c))
    w('  </basematerials>\n')
    for k, (name, shape, colour) in enumerate(p[:3] for p in parts):
        points, tris = printing.indexed(shape, deflection)
        w('  <object id="%d" type="model" name=%s pid="1" pindex="%d">\n'
          % (k + 2, quoteattr(name), colours.index(_colour(colour))))
        w('   <mesh>\n    <vertices>\n')
        for x, y, z in points:
            w('     <vertex x="%s" y="%s" z="%s"/>\n'
              % (_num(x), _num(y), _num(z)))
        w('    </vertices>\n    <triangles>\n')
        for a, b, c in tris:
            w('     <triangle v1="%d" v2="%d" v3="%d"/>\n' % (a, b, c))
        w('    </triangles>\n   </mesh>\n  </object>\n')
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
