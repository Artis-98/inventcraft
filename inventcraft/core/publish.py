"""Getting a model ready for Printables or MakerWorld.

Neither site lets another program upload for you, so this does everything
up to there: a folder with each part to print as its own file, pictures,
and the text ready to paste, how many of each part to print among it.  The
person then uploads it, signed in as themselves.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence, Tuple

SITES = {
    "printables": ("Printables", "https://www.printables.com/model/create"),
    "makerworld": ("MakerWorld", "https://makerworld.com"),
}
LICENCES = ("CC BY 4.0", "CC BY-SA 4.0", "CC BY-NC 4.0", "CC BY-NC-SA 4.0",
            "CC BY-ND 4.0", "CC0 1.0 (public domain)", "All rights reserved")
FORMATS = ("3mf", "stl")
FOLDER = "Publish"
# the pictures a model page wants: the corner view first, it is the cover
VIEWS = (("1 Cover", "iso"), ("2 Front", "front"), ("3 Right", "right"),
         ("4 Top", "top"))


@dataclass
class Piece:
    """One thing to print, and how many of it."""

    name: str
    solids: List[Tuple]         # (name, shape, colour) as a 3MF takes them
    quantity: int = 1


@dataclass
class Result:
    folder: str = ""
    models: List[str] = field(default_factory=list)
    pictures: List[str] = field(default_factory=list)
    text: str = ""              # the description, as written
    skipped: List[str] = field(default_factory=list)


def safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip(" .") or "Model"


def pieces(document: Any, library=None) -> Tuple[List[Piece], List[str]]:
    """What there is to print: the part itself, or each different part of
    an assembly once, with how many.  And what was left out: a part that
    came from the library is bought, not printed."""
    from . import bom, fileformat, threemf
    if not hasattr(document, "occurrences"):
        solids = threemf.pieces_of(document)
        title = getattr(document, "title", "") or "Part"
        return ([Piece(title, solids)] if solids else []), []
    library = library or getattr(document, "library", None)
    if library is None:
        from .parts import PartLibrary
        library = PartLibrary()
    from .asm_to_part import _children
    out: List[Piece] = []
    skipped: List[str] = []
    for row in bom.rows_for(document, getattr(document, "base_dir", ""),
                            library, recurse=True):
        name = os.path.splitext(os.path.basename(row.path))[0] \
            or row.part_number
        try:
            if fileformat.read(row.path).geometry.get("standard_part"):
                skipped.append("%s, %d to buy" % (name, row.quantity))
                continue
            shape = library.shape(row.path)
        except Exception:
            shape = None
        if shape is None:
            skipped.append("%s, cannot be read" % name)
            continue
        look = library.appearance(row.path)
        solids = library.body_looks(row.path)
        shapes = [(name, shape, getattr(look, "colour", "") or None)]
        if solids is not None and solids.fit(shape):
            shapes = [(called, one, own.colour) for called, one, own in zip(
                solids.names, _children(shape), solids)]
        out.append(Piece(name, shapes, row.quantity))
    return out, skipped


def describe(name: str, about: str, made: Sequence[Piece],
             skipped: Sequence[str], licence: str,
             tags: Sequence[str]) -> str:
    """The text for the site: what it is, what to print, what to buy."""
    out = [name, ""]
    if about.strip():
        out += [about.strip(), ""]
    out.append("Print:")
    out += ["- %d x %s" % (p.quantity, p.name) for p in made]
    bought = [s[:-7] for s in skipped if s.endswith(" to buy")]
    if bought:
        out += ["", "You also need:"]
        out += ["- %s x %s" % (s.rsplit(", ", 1)[1], s.rsplit(", ", 1)[0])
                for s in bought]
    out += ["", "Licence: %s" % licence]
    if tags:
        out.append("Tags: %s" % ", ".join(tags))
    out += ["", "Designed in InventCraft."]
    return "\n".join(out) + "\n"


def prepare(document: Any, folder: str, name: str = "", about: str = "",
            tags: Sequence[str] = (), licence: str = LICENCES[0],
            fmt: str = "3mf", pictures: Sequence[Tuple[str, bytes]] = (),
            library=None) -> Result:
    """Everything into ``folder``/Publish/``name``.  A folder already
    there is written over file by file; nothing in it is deleted."""
    from . import fileio, kernel, threemf
    if fmt not in FORMATS:
        raise ValueError("%s is not a format to print: 3mf or stl" % fmt)
    made, skipped = pieces(document, library)
    if not made:
        raise ValueError("there is nothing to print in this")
    name = (name or getattr(document, "title", "") or "Model").strip()
    out = Result(folder=os.path.join(folder, FOLDER, safe(name)),
                 skipped=skipped)
    os.makedirs(out.folder, exist_ok=True)
    taken = set()
    for piece in made:
        base = safe(piece.name) + (" x%d" % piece.quantity
                                   if piece.quantity > 1 else "")
        stem, n = base, 2
        while stem.lower() in taken:
            stem, n = "%s (%d)" % (base, n), n + 1
        taken.add(stem.lower())
        path = os.path.join(out.folder, "%s.%s" % (stem, fmt))
        solids = threemf.at_origin(piece.solids)
        if fmt == "3mf":
            threemf.write(path, solids)
        else:
            # an area for the slicer is not plastic, and an STL cannot say so
            plain = [s[1] for s in solids
                     if not (len(s) > 3 and s[3].get("as"))]
            fileio.write_stl(kernel.compound(plain), path)
        out.models.append(path)
    for label, data in pictures:
        path = os.path.join(out.folder, safe(label) + ".png")
        with open(path, "wb") as f:
            f.write(data)
        out.pictures.append(path)
    out.text = describe(name, about, made, skipped, licence, list(tags))
    with open(os.path.join(out.folder, "Description.txt"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(out.text)
    return out


def split_tags(text: Optional[str]) -> List[str]:
    out: List[str] = []
    for tag in re.split(r"[,;#\n]+", text or ""):
        tag = tag.strip()
        if tag and tag.lower() not in {t.lower() for t in out}:
            out.append(tag)
    return out
