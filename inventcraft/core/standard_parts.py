"""Standard parts for Place from Library, Inventor's Content Center.

Three sources, one way of placing:

* steel profiles are the Frame Generator's own families (frames.py), so
  the library and Insert Frame always offer exactly the same categories,
  standards and sizes, your own families included;
* bolts, screws, nuts and washers are tables here, by ISO standard;
* part families (families.py) are a part drawn once and a table of its
  sizes: the ones InventCraft comes with, and the user's own.

A part is written to a file the first time a size is asked for and reused
after.  The file remembers what it is (``Document.standard_part``), which is how
Change Size knows what to offer when it is opened again on a placed part.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

PROFILE = "profile"
FASTENER = "fastener"
CONTENT = "content"
FAMILY = "family"               # a part and a table of its sizes

@dataclass
class Family:
    """A table of standard sizes of one part, as the library lists it."""

    id: str
    name: str
    standard: str
    category: str               # where it sits in the library's tree
    kind: str                   # profile, hex_bolt, socket_head, nut, washer
    columns: List[str] = field(default_factory=list)
    rows: List[List[Any]] = field(default_factory=list)
    needs_length: bool = False
    lengths: List[float] = field(default_factory=list)
    default_length: float = 0.0
    drive: str = ""             # hex, torx, slot, cross, or none
    ranges: Dict[str, Tuple[float, float]] = field(default_factory=dict)
    source: str = ""
    licence: str = ""
    table: Any = None           # the PartFamily behind it, when it is one

    def sizes(self) -> List[str]:
        return [str(r[0]) for r in self.rows]

    def row(self, size: str) -> Dict[str, float]:
        for r in self.rows:
            if str(r[0]) == str(size):
                return {c: float(v) for c, v in zip(self.columns, r[1:])}
        raise KeyError("%s has no size %s" % (self.name, size))

    def lengths_for(self, size: str) -> List[float]:
        """The standard lengths a size comes in: the family's, inside the
        size's range when the standard gives one."""
        lo, hi = self.ranges.get(size, (0.0, float("inf")))
        return [v for v in self.lengths if lo - 1e-6 <= v <= hi + 1e-6] \
            or list(self.lengths)

    def default_length_for(self, size: str) -> float:
        """A length to start from: about three diameters, inside the
        size's range."""
        choices = self.lengths_for(size)
        if not choices:
            return self.default_length
        try:
            d = self.row(size).get("d", 0.0)
        except KeyError:
            d = 0.0
        if not d or self.kind == PROFILE:
            return self.default_length if self.default_length in choices \
                else choices[len(choices) // 2]
        return min(choices, key=lambda v: abs(v - 3.0 * d))


def fastener_families() -> List[Family]:
    """The bolts, screws, nuts, washers, pins, rings and bearings of the
    standard library (inventcraft/stdlib), each read once."""
    from . import stdlib

    out = []
    for t in stdlib.fasteners() + stdlib.bearings():
        out.append(Family(t.id, t.name, t.standard, t.category, t.kind,
                          list(t.columns), [list(r) for r in t.rows],
                          t.kind in NEEDS_LENGTH, list(t.lengths),
                          20.0 if t.kind != "rod" else 1000.0, t.drive,
                          dict(t.ranges), t.source, t.licence))
    return out


# what is sized by its length as well as its size
NEEDS_LENGTH = {"hex_bolt", "square_bolt", "socket_head", "shoulder",
                "dome", "countersunk", "cheese", "pan", "set_screw", "pin",
                "taper_pin", "spring_pin", "headed_pin", "rod", "pem_standoff",
                "pem_stud"}


def profile_families() -> List[Family]:
    """The Frame Generator's families, as the library lists them: read
    from frames.families() every time, so the two never differ."""
    from . import frames

    out = []
    for fam in frames.families():
        out.append(Family(fam.id, fam.name, fam.standard,
                          fam.category if fam.kind in ("pipe", "cable") else
                          "Structural Shapes/" + (fam.category or "Custom"),
                          PROFILE, list(fam.columns),
                          [list(r) for r in fam.rows], True,
                          [100, 250, 500, 1000, 1500, 2000, 3000, 6000],
                          1000.0))
    return out


def content_families() -> List[Family]:
    """Motors, pulleys, lead screws, extrusions, O-rings, springs and
    boards (content.py), each with its ports."""
    from . import content

    out = []
    for t in content.tables():
        lengths = [float(v) for v in t.get("lengths") or []]
        out.append(Family(t["id"], t["name"], t.get("standard", ""),
                          t["category"], CONTENT, list(t["columns"]),
                          [list(r) for r in t["rows"]], bool(lengths),
                          lengths, float(t.get("default_length", 0.0)),
                          "", {}, "published sizes, see content.py",
                          "Apache-2.0"))
    return out


def listed(fam: Any) -> Family:
    """A part family as the library lists it, the columns that are
    numbers for every size beside each."""
    columns = fam.numbers()
    return Family(fam.id, fam.name, fam.standard,
                  fam.category or "Part Families", FAMILY, columns,
                  [[r["size"]] + [r[c] for c in columns] for r in fam.rows],
                  source=fam.source, licence=fam.licence, table=fam)


def part_families(fresh: bool = False) -> List[Family]:
    """The families that are a part and a table (families.py).  One with
    the id of a standard part gives way to it."""
    from . import families as tables

    return [listed(fam) for fam in tables.library(fresh)]


_fasteners: Optional[List[Family]] = None


def families(fresh: bool = False) -> List[Family]:
    """Every family there is; ``fresh`` looks in the user's library
    folders again for the ones filed there since."""
    global _fasteners
    if _fasteners is None:
        _fasteners = fastener_families() + content_families()
    out = profile_families() + list(_fasteners)
    ids = {fam.id for fam in out}
    for fam in part_families(fresh):
        if fam.id not in ids:
            out.append(fam)
        else:
            from . import families as tables
            tables.left_out[fam.table.path] = (
                "a standard part has the same id, %s" % fam.id)
    return out


def family(family_id: str) -> Family:
    for fam in families():
        if fam.id == family_id:
            return fam
    raise KeyError("the library has no %s" % family_id)


# ------------------------------------------------------------- the spec

def spec(family_id: str, size: str, length: float = 0.0,
         values: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """What a part is made from.  ``values`` are a part family's free
    ones; those not given are at their least."""
    fam = family(family_id)
    out: Dict[str, Any] = {"family": fam.id, "size": str(size)}
    if fam.table is not None:
        from . import families as tables
        held = tables.free_values(fam.table, str(size), values)
        if held:
            out["values"] = held
        return out
    if fam.needs_length:
        out["length"] = float(length or fam.default_length)
    return out


def same(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> bool:
    """Whether two parts are the same size of the same family, whatever
    the table they were made from was like then."""
    def plain(held):
        return {k: v for k, v in (held or {}).items() if k != "stamp"}
    return plain(a) == plain(b)


def outdated(path: str, chosen: Dict[str, Any]) -> bool:
    """Whether a part's own family, its table row or its backbone, has
    been changed since the part was made.  The families InventCraft comes
    with never say so: a new version leaves the parts of old projects as
    they are."""
    from . import families as tables

    try:
        fam = family(chosen["family"]).table
        return fam is not None and fam.own \
            and (spec_of(path) or {}).get("stamp") \
            != tables.stamp(fam, chosen["size"])
    except KeyError:
        return False


def part_name(chosen: Dict[str, Any]) -> str:
    """The file name a size is kept under: ISO 4017 M8 x 30."""
    fam = family(chosen["family"])
    if fam.table is not None:
        # other letters than the plain ones are kept: it is a user's name
        return re.sub(r"[^\w. -]+", "-", description(chosen)).strip()
    text = "%s %s" % (fam.standard or fam.name, chosen["size"])
    if fam.needs_length:
        text += " x %s" % _trim(chosen.get("length", fam.default_length))
    return re.sub(r"[^A-Za-z0-9_. -]+", "-", text).strip()


def _trim(value: float) -> str:
    text = "%.3f" % float(value)
    return text.rstrip("0").rstrip(".")


def description(chosen: Dict[str, Any]) -> str:
    fam = family(chosen["family"])
    said = fam.standard and fam.standard in fam.name
    text = " ".join(t for t in (fam.name, "" if said and fam.table
                                else fam.standard, chosen["size"]) if t)
    for value in (chosen.get("values") or {}).values():
        text += " x %s" % _trim(value)
    if fam.needs_length:
        text += " x %s" % _trim(chosen.get("length", 0.0))
    return text


def write_part(chosen: Dict[str, Any], folder: str) -> str:
    """The part file for a size, written into ``folder`` unless one made
    for exactly this is already there.  Returns its path."""
    from . import fileformat
    from .document import Document

    fam = family(chosen["family"])
    os.makedirs(folder, exist_ok=True)
    if fam.table is not None:
        return _write_family(fam, chosen, folder)
    path = os.path.join(folder, part_name(chosen)
                        + fileformat.extension_for(fileformat.PART))
    if os.path.exists(path):
        try:
            if Document.load(path).standard_part == chosen:
                return path
        except Exception:
            pass
    if fam.kind == PROFILE:
        _write_profile(path, fam, chosen)
    elif fam.kind == CONTENT:
        doc = _content(fam, chosen)
        doc.standard_part = dict(chosen)
        doc.save(path)
    else:
        doc = _fastener(fam, chosen)
        doc.standard_part = dict(chosen)
        doc.save(path)
    return path


def _write_family(fam: Family, chosen: Dict[str, Any], folder: str) -> str:
    """A size of a part family.  A file of the same name that is something
    else is left alone, and this one gets a number after its name."""
    from . import families as tables
    from . import fileformat

    stem = os.path.join(folder, part_name(chosen))
    extension = fileformat.extension_for(fileformat.PART)
    for n in range(1, 1000):
        path = stem + ("" if n == 1 else " (%d)" % n) + extension
        if not os.path.exists(path):
            break
        if same(spec_of(path), chosen):
            if not outdated(path, chosen):
                return path
            break
    doc = build_size(chosen)
    doc.standard_part = dict(chosen, stamp=tables.stamp(fam.table,
                                                        chosen["size"]))
    doc.save(path)
    return path


# the size last built, so what a window showed is not built again to place
_built: Optional[Tuple[Tuple, Any]] = None


def build_size(chosen: Dict[str, Any], keep: bool = False) -> Any:
    """The part for a size of a part family, built but not saved.  With
    ``keep`` it is held for the next one to ask for the same."""
    from . import families as tables

    global _built
    fam = family(chosen["family"]).table
    key = (fam.path, chosen["size"], tables.stamp(fam, chosen["size"]),
           tuple(sorted((chosen.get("values") or {}).items())))
    if _built is not None and _built[0] == key:
        doc = _built[1]
    else:
        doc = tables.make(fam, chosen["size"], chosen.get("values"))
        for name, text in (("Description", description(chosen)),
                           ("Part Number", part_name(chosen))):
            if tables.PROP + name not in fam.columns:
                doc.properties[name] = text
        # the backbone's own is not every size's
        if fam.order_column() and tables.PROP + "Stock Number" \
                not in fam.columns:
            doc.properties.pop("Stock Number", None)
    _built = (key, doc) if keep else None
    return doc


def _write_profile(path: str, fam: Family, chosen: Dict[str, Any]) -> None:
    from . import frames
    from .document import Document

    member = frames.Member(id=1, family=fam.id, size=chosen["size"])
    frames.write_member_part(path, member, frames.family(fam.id),
                             float(chosen["length"]))
    doc = Document.load(path)
    doc.standard_part = dict(chosen)
    doc.properties["Description"] = description(chosen)
    doc.rebuild()
    doc.save(path)


def _fastener(fam: Family, chosen: Dict[str, Any]):
    """A bolt, screw, nut, washer, pin, ring or bearing as an ordinary
    part (fastener_parts.py), its sizes in the part's parameters."""
    from . import fastener_parts
    from .document import Document

    dims = fam.row(chosen["size"])
    doc = Document()
    for key, value in dims.items():
        doc.params.add(key, "%g" % value)
    length = float(chosen.get("length", 0.0))
    if fam.needs_length:
        doc.params.add("L", "%g" % length)
    fastener_parts.build(doc, fam.kind, fam.drive, dims, length)
    fastener_parts.add_thread(doc, fam.kind, dims, length)
    doc.material = "Steel, Mild"
    if fam.kind.startswith("pem_") and dims.get("hole"):
        # what the sheet is punched or cut to, for it to press into
        doc.properties["Mounting Hole"] = "%g" % dims["hole"]
    doc.properties["Description"] = description(chosen)
    doc.properties["Part Number"] = part_name(chosen)
    doc.properties["Stock Number"] = chosen["size"]
    doc.rebuild()
    return doc


def _content(fam: Family, chosen: Dict[str, Any]):
    from . import content

    dims = fam.row(chosen["size"])
    length = float(chosen.get("length", 0.0))
    doc = content.build(fam.id, chosen["size"], dims, length)
    if fam.needs_length:
        doc.params.add("L", "%g" % length)
    if doc.material == "Generic":
        doc.material = "Steel, Mild"
    doc.properties["Description"] = description(chosen)
    doc.properties["Part Number"] = part_name(chosen)
    doc.properties["Stock Number"] = chosen["size"]
    doc.rebuild()
    return doc


# ------------------------------------------------- files from your folders

NATIVE = (".icpart", ".icasm")
FOREIGN = (".step", ".stp", ".iges", ".igs")
PLACEABLE = NATIVE + FOREIGN


def placeable(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in PLACEABLE


def part_for_file(path: str, folder: str) -> str:
    """What an assembly places for a file from one of your own library
    folders: a part or assembly as it is, a STEP or IGES file as a part
    holding its body, written into ``folder`` the first time and reused
    after, the way Inventor's Import keeps a part for each."""
    from . import fileformat
    from .document import Document
    from .features import ImportFeature

    if os.path.splitext(path)[1].lower() not in FOREIGN:
        return path
    source = os.path.normcase(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9_. -]+", "-",
                  os.path.splitext(os.path.basename(path))[0]).strip() \
        or "Imported"
    extension = fileformat.extension_for(fileformat.PART)
    for n in range(1, 1000):
        target = os.path.join(folder, stem + ("" if n == 1 else " (%d)" % n)
                              + extension)
        if not os.path.exists(target):
            break
        try:
            held = next((f for f in Document.load(target).features
                         if isinstance(f, ImportFeature)), None)
        except Exception:
            held = None
        if held is not None and os.path.normcase(
                os.path.abspath(held.path)) == source:
            return target
    doc = Document()
    feature = ImportFeature()
    feature.path = os.path.abspath(path)
    feature.name = stem
    feature.operation = "new"
    doc.add_feature(feature)
    doc.properties["Description"] = stem
    doc.rebuild()
    doc.save(target)
    return target


def spec_of(path: str) -> Optional[Dict[str, Any]]:
    """What a part file was made from in the library, or None."""
    from .document import Document

    if not path or not os.path.exists(path):
        return None
    key = (os.path.normcase(os.path.abspath(path)),
           os.path.getmtime(path))
    if key not in _seen:
        try:
            _seen[key] = dict(Document.load(path, build=False)
                              .standard_part or {}) or None
        except Exception:
            _seen[key] = None
    return _seen[key]


_seen: Dict[Tuple[str, float], Optional[Dict[str, Any]]] = {}
