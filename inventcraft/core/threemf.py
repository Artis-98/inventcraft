"""3MF out: meshes with their colours, laid out on a printer's plate.

A 3MF is a zip: ``3D/3dmodel.model`` holds the objects (points and
triangles, millimetres), a ``basematerials`` group with one colour per
material, and the build: which objects go on the plate and where.  Every
slicer reads it (Bambu Studio, PrusaSlicer, Orca, Cura) and it keeps what
an STL loses: units, names, colours and more than one part.

Bodies of different colours go in as separate objects, which a
multi-material printer maps to its filaments.
"""

from __future__ import annotations

import io
import os
import zipfile
from typing import List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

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


def model_xml(parts: Sequence[Tuple[str, object, Optional[str]]],
              deflection: float = 0.05, source: str = "") -> str:
    """The model file for (name, shape, colour) parts, each placed where
    it already is."""
    colours: List[str] = []
    for _n, _s, colour in parts:
        c = _colour(colour)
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
    for k, (name, shape, colour) in enumerate(parts):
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
    w(' </resources>\n <build>\n')
    for k in range(len(parts)):
        w('  <item objectid="%d"/>\n' % (k + 2))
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
    return path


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
