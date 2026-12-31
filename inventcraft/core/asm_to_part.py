"""An assembly saved as one part, each component a body of it (Inventor's
Shrinkwrap).

What it is for is handing a design on as a single file: to somebody
without the parts, to the community models on the loading screen, to a
render.  Every part becomes a Stored Body, its shape kept inside the new
file exactly where the assembly put it, named for its component, and in
its own appearance, texture and all.  Sub-assemblies are taken apart all
the way down.  Nothing links back: the file opens anywhere.
"""
from __future__ import annotations

import os
from typing import Any, List, Optional, Tuple

from . import fileformat, materials
from .features import StoredBodyFeature, brep_bytes
from .parts import BodyLooks


def _children(shape) -> list:
    from OCP.TopoDS import TopoDS_Iterator
    out = []
    it = TopoDS_Iterator(shape)
    while it.More():
        out.append(it.Value())
        it.Next()
    return out


def leaves(asm, include_hidden: bool = False
           ) -> List[Tuple[str, Any, Any]]:
    """(name, shape where it sits, appearance) for every part in the
    assembly, sub-assemblies opened all the way down."""
    out: List[Tuple[str, Any, Any]] = []
    library = asm.library

    def walk(shape, looks, label, members, depth):
        parts = _children(shape) if looks is not None else []
        if looks is None or len(parts) != len(looks):
            out.append((label, shape, getattr(looks, "whole", None)))
            return
        if isinstance(looks, BodyLooks):
            out.extend(("%s/%s" % (label, name), piece, look) for
                       piece, look, name in zip(parts, looks, looks.names))
            return
        for k, (piece, look) in enumerate(zip(parts, looks)):
            member = members[k] if members and k < len(members) else ""
            name = (os.path.splitext(os.path.basename(member))[0]
                    if member else "%s %d" % (label, k + 1))
            if isinstance(look, list):
                walk(piece, look, "%s/%s" % (label, name),
                     library._members.get(library._key(member)) or [],
                     depth + 1)
            else:
                out.append(("%s/%s" % (label, name), piece, look))

    for occurrence in asm.occurrences:
        if occurrence.suppressed:
            continue
        if not occurrence.visible and not include_hidden:
            continue
        placed = occurrence.placed()
        if placed is None or placed.IsNull():
            continue
        path = asm.component_path(occurrence)
        label = occurrence.label
        if path and fileformat.is_assembly(path):
            walk(placed, library.looks(path), label,
                 library._members.get(library._key(path)) or [], 1)
        else:
            look = library.appearance(path) if path else None
            solids = library.body_looks(path) if path else None
            if solids is not None:
                walk(placed, solids, label, [], 1)
            else:
                out.append((label, placed, look))
    return out


def as_part(asm, include_hidden: bool = False):
    """A new part document holding the assembly as bodies, not saved."""
    from .document import Document
    doc = Document()
    doc.units = getattr(asm, "units", "mm") or "mm"
    from OCP.TopLoc import TopLoc_Location
    lib = materials.library()
    taken = set()
    # a part placed many times is the same shape placed many times: kept
    # once, by the shape it is with its placement taken off
    kept: dict = {}
    for n, (name, shape, look) in enumerate(leaves(asm, include_hidden), 1):
        base = name.replace(":", " ").strip() or "Body"
        unique, k = base, 2
        while unique in taken:
            unique = "%s (%d)" % (base, k)
            k += 1
        taken.add(unique)
        bare = shape.Located(TopLoc_Location())
        trsf = shape.Location().Transformation()
        found = kept.get(hash(bare))
        key = next((k for s, k in found or [] if s.IsSame(bare)), None)
        if key is None:
            key = "body%04d" % n
            doc.stored[key] = brep_bytes(bare)
            kept.setdefault(hash(bare), []).append((bare, key))
        matrix = [trsf.Value(r, c) for r in (1, 2, 3) for c in (1, 2, 3, 4)]
        feature = StoredBodyFeature(name=unique, key=key, transform=matrix)
        doc.add_feature(feature)
        if look is not None:
            doc.body_appearances[unique] = look.name
            if lib.appearance(look.name).colour.lower() \
                    != look.colour.lower():
                # an appearance the library does not know by that name:
                # its colour, at least, kept
                doc.body_colours[unique] = look.colour
    doc.rebuild()
    return doc


def save_as_part(asm, path: str, include_hidden: bool = False,
                 thumbnail: Optional[bytes] = None) -> str:
    """Write the assembly to ``path`` as one multi-body part."""
    doc = as_part(asm, include_hidden)
    doc.properties["Description"] = (
        "Saved from the assembly %s" % (getattr(asm, "title", "") or ""))
    return doc.save(path, thumbnail=thumbnail)
