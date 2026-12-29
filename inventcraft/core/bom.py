"""What an assembly is made of, counted up.

A parts list and a balloon are two ways of showing the same thing, so both
read from here rather than each working it out.  The list is grouped by the
file a component came from, because two occurrences of the same file are two
of one part, not two parts - which is the whole point of counting.

Nothing in here knows about drawings or about paper.  It is handed a
document and gives back rows, and it is the drawing that decides where they
go and how wide the columns are.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from . import fileformat

# Which columns a parts list can show, and what each one is called on the
# sheet.  The keys are what a Row answers to.
COLUMNS = {
    "item": "ITEM",
    "qty": "QTY",
    "part_number": "PART NUMBER",
    "description": "DESCRIPTION",
    "material": "MATERIAL",
    "mass": "MASS",
    "vendor": "VENDOR",
    "vendor_part": "VENDOR PART NO.",
    "link": "LINK",
    "length": "LENGTH",
    "total_length": "TOTAL LENGTH",
}

# the vendor columns are the part's own properties by these names
VENDOR_PROPERTIES = {"vendor": "Vendor", "vendor_part": "Vendor Part Number",
                     "link": "Vendor Link"}

DEFAULT_COLUMNS = ("item", "qty", "part_number", "description", "material")

# A column can also be any one of a part's own properties, the ones typed
# into its Properties window, spelled "prop:" and the property's name.
PROP = "prop:"


def heading(column: str) -> str:
    """What a column is called at the top of the table."""
    if column.startswith(PROP):
        return column[len(PROP):].upper()
    return COLUMNS.get(column, column.upper())


def property_names(rows: Sequence["Row"]) -> List[str]:
    """Every property name any row has, in the order they were first met."""
    out: List[str] = []
    for row in rows:
        for name in row.extra:
            if name not in out:
                out.append(name)
    return out

# Millimetres, at a text height of 3.5.  A parts list that has to be read
# across a workshop is mostly part number and description.
DEFAULT_WIDTHS = {
    "item": 12.0, "qty": 12.0, "part_number": 45.0,
    "description": 60.0, "material": 32.0, "mass": 20.0,
}


@dataclass
class Row:
    """One line of a parts list: one part, however many times it appears."""

    item: int = 0
    quantity: int = 1
    part_number: str = ""
    description: str = ""
    material: str = ""
    mass: str = ""
    # the file this row counts, normalised, so a balloon can find its row
    key: str = ""
    path: str = ""
    occurrences: List[int] = field(default_factory=list)
    # the other files on this line: equal frame members, a file each
    also: List[str] = field(default_factory=list)
    # everything the part's Properties window holds, for "prop:" columns
    extra: Dict[str, str] = field(default_factory=dict)

    def value(self, column: str) -> str:
        if column.startswith(PROP):
            return str(self.extra.get(column[len(PROP):], ""))
        if column == "item":
            return str(self.item)
        if column == "qty":
            return str(self.quantity)
        if column in VENDOR_PROPERTIES:
            return _own(self.extra, VENDOR_PROPERTIES[column])
        if column in ("length", "total_length"):
            # a cut or routed part's length: a frame member's, a pipe's,
            # a cable's, from its Length property; the total for them all
            try:
                each = float(self.extra.get("Length", ""))
            except ValueError:
                return ""
            if column == "total_length":
                each *= self.quantity
            return "%.0f mm" % each
        return str(getattr(self, {"part_number": "part_number",
                                  "description": "description",
                                  "material": "material",
                                  "mass": "mass"}.get(column, column), ""))

    def to_dict(self) -> Dict[str, Any]:
        return {"item": self.item, "quantity": self.quantity,
                "part_number": self.part_number,
                "description": self.description, "material": self.material,
                "mass": self.mass, "key": self.key, "path": self.path,
                "occurrences": list(self.occurrences),
                **({"also": list(self.also)} if self.also else {}),
                "extra": dict(self.extra)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Row":
        return cls(item=int(d.get("item", 0)),
                   quantity=int(d.get("quantity", 1)),
                   part_number=str(d.get("part_number", "")),
                   description=str(d.get("description", "")),
                   material=str(d.get("material", "")),
                   mass=str(d.get("mass", "")),
                   key=str(d.get("key", "")), path=str(d.get("path", "")),
                   occurrences=[int(i) for i in d.get("occurrences", [])],
                   also=[str(p) for p in d.get("also") or []],
                   extra={str(k): str(v) for k, v
                          in (d.get("extra") or {}).items()})


def key_for(path: str) -> str:
    """The one spelling of a path that two references can be compared by."""
    if not path:
        return ""
    return os.path.normcase(os.path.abspath(path))


_SHARED: Dict[str, Any] = {}
# the cut pieces met so far, by everything about them but their shape
_PIECES: Dict[str, List[Any]] = {}
# what a frame writes a member's part as; anything more in it was put
# there by hand, and makes it a part of its own
_MEMBER_FEATURES = {"sketch", "extrude", "frame_ends"}


def part_key(path: str) -> str:
    """What a parts list counts a file by: the file, but for frame
    members of the same section, length, ends and material, which are one
    part to whoever saws them, the same line."""
    own = key_for(path)
    if not own.endswith(".icpart"):
        return own
    try:
        stamp = os.stat(path)
    except OSError:
        return own
    mark = (stamp.st_mtime_ns, stamp.st_size)
    hit = _SHARED.get(own)
    if hit is None or hit[0] != mark:
        hit = _SHARED[own] = (mark, _member_key(path))
    return hit[1] or own


def _member_key(path: str) -> str:
    import json
    try:
        held = fileformat.read(path).geometry
    except Exception:                                   # noqa: BLE001
        return ""
    features = held.get("features") or []
    if not features or features[-1].get("type") != "frame_ends" or any(
            f.get("type") not in _MEMBER_FEATURES for f in features):
        return ""
    ends = {k: v for k, v in features[-1].items()
            if k not in ("id", "name", "source", "sketch_id", "extrude_id")}
    said = {k: v for k, v in (held.get("properties") or {}).items()
            if k != "Length"}

    def key(what) -> str:
        return "member " + json.dumps([
            os.path.dirname(key_for(path)), what, said,
            held.get("material"), held.get("density"),
            held.get("appearance")], sort_keys=True, default=str)
    if not ends.get("cuts") and not ends.get("notches"):
        return key(ends)
    # Cut ends can be the same piece turned round, which their numbers do
    # not show: the pieces themselves are held against each other
    try:
        from . import frames, samepiece
        piece = samepiece.Piece(frames.member_solid(
            ends["kind"], ends["dims"], features[-1].get("source", ""),
            bool(ends.get("mirror")), float(ends["length"]),
            float(ends.get("extend_a", 0)), float(ends.get("extend_b", 0)),
            ends.get("cuts") or [], ends.get("notches") or []), ends["kind"])
    except Exception:                                   # noqa: BLE001
        return key(ends)
    alike = _PIECES.setdefault(key([ends.get("family"), ends.get("size")]), [])
    for other, own in alike:
        if other.same(piece):
            return own
    own = key(ends)
    alike.append((piece, own))
    return own


def weight_text(grams: Optional[float]) -> str:
    """A weight as a parts list has it."""
    if not grams:
        return ""
    return "%.1f g" % grams if grams < 10000.0 else "%.2f kg" % (
        grams / 1000.0)


def rows_for(document, base_dir: str = "", library=None,
             recurse: bool = False, mass: bool = False) -> List[Row]:
    """The parts list for a document, as rows in item order.

    An assembly is counted occurrence by occurrence; a part is one row of
    itself, because a drawing of a single part with a list on it is a
    perfectly ordinary thing and refusing to make one would be silly.

    ``recurse`` walks into sub-assemblies and counts the parts inside them
    instead of the sub-assembly itself - Inventor calls that a parts-only
    list.  Left off, a sub-assembly is one line, which is the structured
    view and the one a shop floor usually wants.  ``mass`` also weighs
    one of each, which means building every part.
    """
    occurrences = getattr(document, "occurrences", None)
    if occurrences is None:
        row = _row_for_part(document, base_dir)
        if mass:
            row.mass = weight_text(mass_grams(row.path, library))
        return [row]

    base = base_dir or getattr(document, "base_dir", "") or ""
    grouped: Dict[str, Row] = {}
    order: List[str] = []
    for occurrence in occurrences:
        if occurrence.suppressed or occurrence.reference or occurrence.weld:
            continue
        _collect(occurrence, base, library, recurse, grouped, order, document)

    out = []
    for index, key in enumerate(order):
        row = grouped[key]
        row.item = index + 1
        if mass:
            row.mass = weight_text(mass_grams(row.path, library))
        out.append(row)
    return out


def _collect(occurrence, base: str, library, recurse: bool,
             grouped: Dict[str, Row], order: List[str], parent) -> None:
    held = str(occurrence.ref.path or "")
    # an assembly not saved yet keeps its parts by their whole paths
    path = occurrence.ref.resolve(base) if base else (
        os.path.normpath(held) if held and os.path.isabs(held) else "")
    if recurse and path and fileformat.is_assembly(path):
        inner = _open(path, library)
        if inner is not None:
            for child in getattr(inner, "occurrences", []):
                if not child.suppressed and not child.reference \
                        and not child.weld:
                    _collect(child, os.path.dirname(os.path.abspath(path)),
                             library, recurse, grouped, order, inner)
            return

    own = key_for(path)
    key = (part_key(path) if own else "") \
        or (occurrence.ref.path or occurrence.label).lower()
    if key in grouped:
        row = grouped[key]
        row.quantity += 1
        row.occurrences.append(occurrence.id)
        if own and own != row.key and path not in row.also:
            row.also.append(path)
        return

    name = os.path.splitext(occurrence.ref.name or "")[0] or occurrence.label
    # An occurrence is named "Side:2" - the colon and the number are the
    # instance, not the part, and a parts list counts parts.
    if ":" in name:
        name = name.rsplit(":", 1)[0]
    document = _open(path, library) if path else None
    grouped[key] = Row(
        quantity=1,
        part_number=_property(document, "part_number", name),
        description=_property(document, "description", ""),
        material=_property(document, "material", ""),
        key=own or key, path=path, occurrences=[occurrence.id],
        extra=_properties(document))
    order.append(key)


def _row_for_part(document, base_dir: str) -> Row:
    path = getattr(document, "path", "") or ""
    name = os.path.splitext(os.path.basename(path))[0] if path else "Part1"
    return Row(item=1, quantity=1,
               part_number=_property(document, "part_number", name),
               description=_property(document, "description", ""),
               material=_property(document, "material", ""),
               key=key_for(path), path=path, extra=_properties(document))


def _own(extra: Dict[str, str], name: str) -> str:
    """A part's own property, spelled as agents spell it, or as the
    Properties window does: Vendor Part Number, VendorPartNumber."""
    return str(extra.get(name) or extra.get(name.replace(" ", "")) or "")


def purchase_list(rows: Sequence[Row]) -> List[List[str]]:
    """What to buy, by vendor: a header and a line per bought part, those
    with a vendor or a vendor part number, grouped by vendor."""
    bought = [r for r in rows
              if _own(r.extra, "Vendor")
              or _own(r.extra, "Vendor Part Number")]
    bought.sort(key=lambda r: (r.extra.get("Vendor", "").lower(),
                               r.part_number.lower()))
    out = [["Vendor", "Vendor Part Number", "Qty", "Part Number",
            "Description", "Link"]]
    for r in bought:
        out.append([r.extra.get("Vendor", ""),
                    _own(r.extra, "Vendor Part Number"),
                    str(r.quantity), r.part_number, r.description,
                    _own(r.extra, "Vendor Link")])
    return out


def _properties(document) -> Dict[str, str]:
    held = getattr(document, "properties", None)
    if not isinstance(held, dict):
        return {}
    return {str(k): str(v) for k, v in held.items() if str(v)}


def _property(document, name: str, fallback: str) -> str:
    """A document's own answer, or the fallback when it has nothing to say.

    Looked up by several spellings because a part, an assembly and a drawing
    each grew their properties separately and none of them is wrong.
    """
    if document is None:
        return fallback
    properties = getattr(document, "properties", None)
    if isinstance(properties, dict):
        for spelling in (name, name.replace("_", " ").title(),
                         name.title().replace("_", "")):
            value = properties.get(spelling)
            if value:
                return str(value)
    direct = getattr(document, name, None)
    if direct and str(direct) != "Generic":
        return str(direct)
    return fallback


class _Peeked:
    """What a parts list needs of a part, read from its file, not built.

    Opening a part as a document rebuilds it, every feature, and a list
    of what an assembly is made of only wants its properties and its
    material: on a 48 part machine that was the difference between the
    table coming up at once and coming up in half a minute.
    """

    def __init__(self, path: str, geometry: Dict[str, Any]) -> None:
        self.path = path
        self.properties = {str(k): str(v) for k, v
                           in (geometry.get("properties") or {}).items()}
        self.material = str(geometry.get("material", "Generic") or "Generic")
        self.units = str(geometry.get("units", "mm") or "mm")
        stored = geometry.get("density")
        density = None
        try:
            from . import materials
            known = materials.library().materials.get(self.material)
            density = known.density if known is not None else None
        except Exception:
            density = None
        self.density = float(stored) if stored is not None else (
            density if density is not None else 1.0)


def _open(path: str, library) -> Optional[Any]:
    """The document at a path, without insisting on it being there.

    An assembly is opened, since what it holds is wanted; a part is only
    read, since only what it says about itself is.
    """
    if not path or not os.path.exists(path):
        return None
    try:
        from . import assembly, fileformat
        if fileformat.peek(path).type == fileformat.PART:
            return _Peeked(path, fileformat.read(path).geometry)
        return assembly.open_any(path)
    except Exception:
        return None


# ----------------------------------------------------------------- mass

_MASSES: Dict[str, Any] = {}


def weigh_together(shape, wait=None) -> int:
    """Every different piece of an assembly that has not been measured,
    measured on all cores at once; the list then only adds them up."""
    from OCP.TopLoc import TopLoc_Location

    from . import kernel, workers
    if shape is None or shape.IsNull():
        return 0
    found: Dict[int, List[Any]] = {}
    alone = []
    for piece in kernel.pieces(shape):
        piece = piece.Located(TopLoc_Location())
        same = found.setdefault(hash(piece), [])
        if not any(p.IsEqual(piece) for p in same):
            same.append(piece)
            alone.append(piece)
    try:
        return workers.measure(kernel.compound(alone), wait) \
            if len(alone) > 1 else 0
    except Exception:                                   # noqa: BLE001
        return 0                        # one at a time then, as ever


def mass_grams(path: str, library, density_of=None) -> Optional[float]:
    """What one of the file at ``path`` weighs, in grams, or None.

    A part is its body's volume times its material's density; an assembly
    is what its parts weigh, each as many times as it is used.  Worked out
    once per file as it stands on disk.
    """
    if not path or not os.path.exists(path):
        return None
    try:
        stamp = os.stat(path)
        # an assembly weighs what is under it, however deep, and a part
        # goes by the files it takes its parameters from too
        from .parts import stamp_of
        under = stamp_of(path)
    except OSError:
        return None
    key = (key_for(path), stamp.st_mtime_ns, stamp.st_size, under)
    if key in _MASSES:
        return _MASSES[key]
    found = None
    document = _open(path, library)
    if document is not None and getattr(document, "occurrences", None)             is not None:
        total = 0.0
        for row in rows_for(document, os.path.dirname(os.path.abspath(path)),
                            library, recurse=True):
            each = mass_grams(row.path, library)
            if each is None:
                total = None
                break
            total += each * row.quantity
        if total is not None and library is not None and any(
                o.weld or str(o.ref.path or "").lower().endswith(".icasm")
                for o in document.occurrences):
            # its weld beads are on no list, and weigh all the same
            from .welds import report
            try:
                sub = library.sub_assembly(path)
                total += sum(r["mass_g"] for r in report(sub, True)) \
                    if sub is not None else 0.0
            except Exception:                           # noqa: BLE001
                pass
        found = total
    elif document is not None and library is not None:
        try:
            from . import kernel
            shape = library.shape(path)
            if shape is not None:
                found = kernel.volume(shape) / 1000.0 * float(
                    getattr(document, "density", 1.0) or 1.0)
                from .inspection import contents
                held = contents(document)
                if held:
                    found += held[1]
            elif _empty(path):
                found = 0.0
        except Exception:
            found = None
    _MASSES[key] = found
    return found


def _empty(path: str) -> bool:
    """Whether a part has no body because it was never given one.

    A skeleton of sketches weighs nothing.  Taken for a part that could
    not be weighed, it left the whole assembly around it unweighed, and
    the title block fell back to the volume of it all in one density.
    """
    from .document import Document
    part = Document.load(path)
    return part.shape is None and not any(f.error for f in part.features)


# --------------------------------------------------------------- writing

def write_properties(path: str, changes: Dict[str, str]) -> None:
    """Change some of a closed file's properties, and nothing else in it.

    The file is copied member by member with only its properties changed,
    so whatever else it holds, its thumbnail and anything a later version
    adds, comes through untouched.  An empty value takes a property away.
    """
    if not changes:
        return

    def change(geometry):
        held = {str(k): str(v) for k, v
                in (geometry.get("properties") or {}).items()}
        for name, value in changes.items():
            if str(value).strip():
                held[name] = str(value)
            else:
                held.pop(name, None)
        geometry["properties"] = held
    _rewrite(path, change)


def write_material(path: str, name: str) -> None:
    """Give a closed part another material, its density with it."""
    from . import materials

    def change(geometry):
        geometry["material"] = name
        known = materials.library().materials.get(name)
        if known is not None:
            geometry["density"] = known.density
        else:
            geometry.pop("density", None)
    _rewrite(path, change)


def _rewrite(path: str, change) -> None:
    """A closed file with its geometry changed by ``change`` and every
    other member copied as it was."""
    import json
    import zipfile
    from . import fileformat
    with zipfile.ZipFile(path, "r") as archive:
        members = [(info, archive.read(info.filename))
                   for info in archive.infolist()]
    temporary = fileformat.saving_name(path)
    try:
        with zipfile.ZipFile(temporary, "w") as archive:
            for info, payload in members:
                if info.filename == fileformat.GEOMETRY_NAME:
                    geometry = json.loads(payload.decode("utf-8"))
                    change(geometry)
                    payload = json.dumps(geometry, indent=1).encode("utf-8")
                archive.writestr(info, payload,
                                 compress_type=info.compress_type)
        from . import gittree
        mirror = gittree.before_save(path)
        fileformat.swap_in(temporary, path)
        if mirror:
            gittree.after_save(path)
    except Exception:
        if os.path.exists(temporary):
            try:
                os.remove(temporary)
            except OSError:
                pass
        raise


def row_for_key(rows: Sequence[Row], key: str) -> Optional[Row]:
    """Which row a balloon pointing at this file belongs to."""
    if not key:
        return None
    wanted = key_for(key) if os.path.isabs(key) else key
    for row in rows:
        if row.key == wanted or row.path == key or any(
                key_for(p) == wanted for p in row.also):
            return row
    # a drawing that has moved folders still knows the file name
    name = os.path.basename(key).lower()
    for row in rows:
        if os.path.basename(row.path).lower() == name:
            return row
    return None
