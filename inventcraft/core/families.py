"""Part families: one part, and a table of the sizes it comes in.

A family is two files beside each other with the same name:

    <id>.icpart   the backbone, an ordinary part whose parameters are the
                  dimensions that vary
    <id>.csv      the table, one row per size

The table starts with ``# key: value`` lines as the standard library's do
(stdlib.py): id, name, standard, category, source, licence, keywords (more
words to find it by), and

    # choose: bore, mounting     the columns the user picks by, in order
    # free: stroke 10 2000 1     a value of the user's own: least, most and
                                 step, or the names of columns that hold
                                 the least and the most of each size; one
                                 line per value

    # labels: L = Body length     what a column is called on screen, parted by
                                 commas.  With any at all, only the
                                 columns that have one are shown as
                                 dimensions when the part is picked

and then a header and the rows.  The first column is ``size``, a name no
other row has.  Every other column is one of

    a parameter of the backbone       its value in millimetres or degrees;
                                      a dimension by its own name, d7, too
    on:<feature name>                 1 where the feature is there, 0 where
                                      it is suppressed
    prop:<property>                   a property of the part, such as
                                      prop:Stock Number for an order number
    anything else                     only to choose by or to look up

Making a size is opening the backbone, putting the row in and saving it
under another name, so the part made is an ordinary part.

``library()`` is every family there is: the ones InventCraft comes with
and the ones in the user's library folders.  One that cannot be read is
left out and its reason kept in ``left_out``, so a wrong table never takes
the library with it.  standard_parts.py lists them with the bolts and
profiles, and places and resizes them the same way.
"""
from __future__ import annotations

import csv
import io
import os
import re
import shutil
import zlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

ON = "on:"
PROP = "prop:"


@dataclass
class Free:
    """A value the user types: a stroke, a rail's length."""

    name: str
    least: Union[float, str]
    most: Union[float, str]
    step: float = 0.0

    def limits(self, row: Dict[str, Any]) -> Tuple[float, float]:
        """The least and the most for one size."""
        return tuple(float(row[v]) if isinstance(v, str) else float(v)
                     for v in (self.least, self.most))


@dataclass
class PartFamily:
    """A family's table, as read, and where its backbone is."""

    id: str
    name: str
    standard: str = ""
    category: str = ""
    source: str = ""
    licence: str = ""
    choose: List[str] = field(default_factory=list)
    free: List[Free] = field(default_factory=list)
    columns: List[str] = field(default_factory=list)
    rows: List[Dict[str, Any]] = field(default_factory=list)
    path: str = ""                  # the table's file
    keywords: str = ""
    own: bool = False               # in one of the user's library folders
    labels: Dict[str, str] = field(default_factory=dict)

    @property
    def backbone(self) -> str:
        return os.path.splitext(self.path)[0] + ".icpart"

    def sizes(self) -> List[str]:
        return [row["size"] for row in self.rows]

    def row(self, size: str) -> Dict[str, Any]:
        for row in self.rows:
            if row["size"] == str(size):
                return row
        raise KeyError("%s has no size %s" % (self.name, size))

    def order_column(self) -> str:
        """The column with the order numbers, or none."""
        return next((c for c in (PROP + "Stock Number", PROP + "Part Number",
                                 PROP + "Vendor Part Number")
                     if c in self.columns), "")

    def order_number(self, size: str) -> str:
        column = self.order_column()
        return str(self.row(size).get(column, "")) if column else ""

    def numbers(self) -> List[str]:
        """The columns that hold a number for every size, to look up."""
        return [c for c in self.columns
                if not c.startswith((ON, PROP)) and self.rows
                and all(isinstance(r.get(c), float) for r in self.rows)]

    def label(self, column: str) -> str:
        """What a column is called: rail_length is Rail length."""
        if column in self.labels:
            return self.labels[column]
        if column == PROP + "Stock Number":
            return "Order number"
        text = column.split(":", 1)[-1].replace("_", " ").strip()
        return text[:1].upper() + text[1:]

    def dimensions(self) -> List[str]:
        """The numbers to show of a size: not what is picked or typed, nor
        what only says how far that may go."""
        used = set(self.choices()) | {f.name for f in self.free} | {
            v for f in self.free for v in (f.least, f.most)}
        return [c for c in self.numbers() if c not in used
                and (not self.labels or c in self.labels)]

    def choices(self) -> List[str]:
        """The columns to pick by: the ones the table names, and the size
        after them where two rows are alike in all of those."""
        named = [c for c in self.choose if c == "size" or c in self.columns]
        if "size" not in named and len(
                {tuple(r.get(c) for c in named) for r in self.rows}) \
                != len(self.rows):
            named.append("size")
        return named

    def matching(self, chosen: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The rows that have all the values chosen so far."""
        return [row for row in self.rows
                if all(row.get(k) == v for k, v in chosen.items())]


def _value(text: str) -> Any:
    text = text.strip()
    try:
        return float(text)
    except ValueError:
        return text


def _on(value: Any) -> bool:
    """Whether an on: column says the feature is there."""
    return str(value).strip().lower() not in ("", "0", "0.0", "no", "off",
                                              "false")


def parse(text: str, name: str = "table") -> PartFamily:
    """A family from the text of its table; ``name`` is what a message
    calls it, and its id when it has none."""
    meta: Dict[str, str] = {}
    free: List[Free] = []
    body: List[str] = []
    for line in io.StringIO(text.lstrip("\ufeff"), newline=None):
        # a spreadsheet writes its own commas after a note
        if not body and line.startswith("#"):
            key, _, value = line[1:].partition(":")
            key, value = key.strip(), value.strip().rstrip(",;").strip()
            if key == "free":
                free.append(_free(value, name))
            elif value:
                meta[key] = value
        elif line.strip().strip(",;"):
            body.append(line)
    # a spreadsheet in a language with decimal commas parts by semicolons
    semi = bool(body) and body[0].count(";") > body[0].count(",")
    reader = csv.reader(body, delimiter=";" if semi else ",")
    header = [h.strip() for h in next(reader, [])]
    if not header or header[0] != "size":
        raise ValueError("%s: the first column has to be size" % name)
    if len(set(header)) != len(header):
        raise ValueError("%s: two columns have the same name" % name)
    rows = []
    for line in reader:
        if len(line) != len(header):
            raise ValueError("%s: %s has %d values for %d columns" % (
                name, line[0], len(line), len(header)))
        rows.append({h: _cell(h, v.replace(",", ".")
                              if semi and re.fullmatch(r"-?\d+,\d+",
                                                       v.strip()) else v)
                     for h, v in zip(header, line)})
    if len({row["size"] for row in rows}) != len(rows):
        raise ValueError("%s: two rows have the same size" % name)
    choose = [c.strip() for c in meta.get("choose", "size").split(",")
              if c.strip()]
    return PartFamily(meta.get("id", name), meta.get("name", name),
                      meta.get("standard", ""), meta.get("category", ""),
                      meta.get("source", ""), meta.get("licence", ""),
                      choose, free, header[1:], rows,
                      keywords=meta.get("keywords", ""),
                      labels={k.strip(): v.strip() for k, eq, v in (
                          part.partition("=") for part in
                          meta.get("labels", "").split(",")) if eq
                          and v.strip()})


def _cell(column: str, text: str) -> Any:
    return text.strip() if column == "size" or column.startswith(PROP) \
        else _value(text)


def _free(text: str, name: str) -> Free:
    words = text.split()
    if len(words) not in (3, 4):
        raise ValueError("%s: free needs a name, a least and a most" % name)
    try:
        step = float(words[3]) if len(words) > 3 else 0.0
    except ValueError:
        raise ValueError("%s: the step of %s has to be a number"
                         % (name, words[0]))
    return Free(words[0], _value(words[1]), _value(words[2]), step)


def read(path: str) -> PartFamily:
    with open(path, encoding="utf-8-sig", newline="") as fp:
        text = fp.read()
    fam = parse(text, os.path.splitext(os.path.basename(path))[0])
    fam.path = os.path.abspath(path)
    return fam


def _text(value: Any) -> str:
    return "%.10g" % value if isinstance(value, float) else str(value)


def table_text(fam: PartFamily) -> str:
    """The family as its file has it."""
    out = io.StringIO()
    for key in ("id", "name", "standard", "category", "source", "licence",
                "keywords"):
        if getattr(fam, key):
            out.write("# %s: %s\n" % (key, getattr(fam, key)))
    out.write("# choose: %s\n" % ", ".join(fam.choose or ["size"]))
    if fam.labels:
        out.write("# labels: %s\n" % ", ".join(
            "%s = %s" % kv for kv in fam.labels.items()))
    for free in fam.free:
        out.write("# free: %s %s %s%s\n" % (
            free.name, _text(free.least), _text(free.most),
            " " + _text(free.step) if free.step else ""))
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["size"] + fam.columns)
    for row in fam.rows:
        writer.writerow([_text(row.get(c, ""))
                         for c in ["size"] + fam.columns])
    return out.getvalue()


def write(fam: PartFamily, path: str) -> str:
    with open(path, "w", encoding="utf-8", newline="") as fp:
        fp.write(table_text(fam))
    return path


# ------------------------------------------------------- every family

# why a table was left out of the library: its path, and the words
left_out: Dict[str, str] = {}

_tables: Dict[str, Tuple[Tuple[float, int], Any]] = {}
_library: Optional[Tuple[Tuple[str, ...], List[PartFamily]]] = None
FOLDERS = 300                   # of the user's own, looked through


def _table(path: str) -> Union[PartFamily, str, None]:
    """A CSV file as a family, or why it is not one, or None when it is
    some other table and nothing to do with this."""
    try:
        stat = os.stat(path)
        key = (stat.st_mtime, stat.st_size)
        if path in _tables and _tables[path][0] == key:
            fam = _tables[path][1]
        else:
            fam = _read_table(path)
            _tables[path] = (key, fam)
    except OSError as exc:
        return exc.strerror or str(exc)
    if isinstance(fam, PartFamily) and not os.path.exists(fam.backbone):
        return "its part %s is missing" % os.path.basename(fam.backbone)
    return fam


def _read_table(path: str) -> Union[PartFamily, str, None]:
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as fp:
            head = fp.read(4096)
        if not (re.search(r"^#\s*(choose|free)\s*:", head, re.M)
                or re.match(r"(#[^\n]*\n|\s*\n)*size\s*[,;]", head)):
            return None
        fam = read(path)
        if not fam.rows:
            return "it has no sizes"
        wrong = problems(fam)
        return wrong[0] if wrong else fam
    except UnicodeDecodeError:
        return "it is not saved as UTF-8"
    except (ValueError, csv.Error) as exc:
        words, stem = str(exc), os.path.splitext(os.path.basename(path))[0]
        return words[len(stem) + 2:] if words.startswith(stem + ": ") \
            else words


def in_folder(folder: str) -> List[PartFamily]:
    """The families in one folder, without the folders inside it."""
    out = []
    try:
        names = sorted(n for n in os.listdir(folder)
                       if n.lower().endswith(".csv"))
    except OSError:
        return out
    for name in names:
        path = os.path.join(os.path.abspath(folder), name)
        fam = _table(path)
        if isinstance(fam, PartFamily):
            left_out.pop(path, None)
            out.append(fam)
        elif fam:
            left_out[path] = fam
    return out


def shipped() -> List[PartFamily]:
    """The families InventCraft comes with (inventcraft/stdlib/families)."""
    from . import stdlib

    return in_folder(os.path.join(stdlib.folder(), "families"))


def _own_folders() -> Tuple[str, ...]:
    from . import prefs

    return tuple(prefs.prefs().library_folders)


def _walk(folder: str) -> List[str]:
    """A library folder and the ones inside it, the nearest first."""
    out = [os.path.abspath(folder)]
    for here in out:
        if len(out) >= FOLDERS:
            break
        try:
            with os.scandir(here) as entries:
                out += sorted(e.path for e in entries if e.is_dir()
                              and not e.name.startswith(".")
                              and e.name != "OldVersions")
        except OSError:
            continue
    return out[:FOLDERS]


def _filed(folder: str) -> set:
    """The tables a library folder's library.json lists."""
    from . import libsearch

    held = libsearch._index(folder).get("families")
    return {os.path.normcase(os.path.abspath(os.path.join(
        folder, *key.split("/")))) for key in held} \
        if isinstance(held, dict) else set()


def library(fresh: bool = False) -> List[PartFamily]:
    """Every family there is, InventCraft's own first.  The folders are
    looked through once, and again when ``fresh``: when the library's
    window opens, or something is filed in it."""
    global _library
    own = _own_folders()
    if _library is not None and _library[0] == own and not fresh:
        return _library[1]
    left_out.clear()
    out = shipped()
    ids = {fam.id: fam for fam in out}
    for folder in own:
        found = [fam for here in _walk(folder) for fam in in_folder(here)]
        # of two with the same id the one that was filed there stays, and
        # a copy lying about gives way
        filed = _filed(folder)
        found.sort(key=lambda fam: os.path.normcase(fam.path) not in filed)
        for fam in found:
            fam.own = True
            other = ids.get(fam.id)
            if other is None:
                ids[fam.id] = fam
                out.append(fam)
            elif other.path != fam.path:
                left_out[fam.path] = (
                    "%s has the same id, %s" % (other.name, fam.id))
    _library = (own, out)
    return out


def find(family_id: str) -> PartFamily:
    for fam in library():
        if fam.id == family_id:
            return fam
    raise KeyError("the library has no %s" % family_id)


# ------------------------------------------------------- making a size

def free_values(fam: PartFamily, size: str,
                values: Optional[Dict[str, float]] = None
                ) -> Dict[str, float]:
    """The free values of a size, all of them: the ones given, each inside
    its limits and on its step, and the least of the others."""
    row = fam.row(size)
    values = dict(values or {})
    out = {}
    for free in fam.free:
        least, most = free.limits(row)
        value = float(values.pop(free.name, least))
        if not least - 1e-9 <= value <= most + 1e-9:
            raise ValueError("%s has to be from %g to %g"
                             % (free.name, least, most))
        if free.step and abs((value - least) / free.step
                             - round((value - least) / free.step)) > 1e-6:
            raise ValueError("%s goes in steps of %g from %g"
                             % (free.name, free.step, least))
        out[free.name] = value
    if values:
        raise KeyError("%s has no free value %s"
                       % (fam.name, ", ".join(sorted(values))))
    return out


def stamp(fam: PartFamily, size: str) -> str:
    """What a size was made from, in a few letters: another once its row
    or its backbone is changed."""
    try:
        with open(fam.backbone, "rb") as fp:
            part = zlib.crc32(fp.read())
    except OSError:
        part = 0
    row = fam.row(size)
    return "%08x" % zlib.crc32(repr(sorted(
        (k, _text(v)) for k, v in row.items())).encode("utf-8"), part)


def make(fam: PartFamily, size: str,
         values: Optional[Dict[str, float]] = None) -> Any:
    """The part for a size: the backbone with the row put in, built.
    ``values`` are the free ones, each inside its limits.  A size that
    does not build is a ValueError that says so."""
    from . import modelstates
    from .document import Document

    row = fam.row(size)
    values = free_values(fam, size, values)
    doc = Document.load(fam.backbone, build=False)
    if doc.model_states.states:
        # a size is one part: the backbone's Primary, and no variants
        doc.model_states.activate(doc, modelstates.PRIMARY)
        doc.model_states = modelstates.ModelStates()
    # an end-of-part marker left half way up is not part of the family
    doc.rollback_index = None
    names = set(parameter_names(doc))
    by_name = {f.name: f for f in doc.features}
    for column in fam.columns:
        value = row[column]
        if column.startswith(ON):
            if column[len(ON):] not in by_name:
                raise ValueError("the part has no feature %s"
                                 % column[len(ON):])
            by_name[column[len(ON):]].suppressed = not _on(value)
        elif column.startswith(PROP):
            doc.properties[column[len(PROP):]] = value
        elif column in names and column not in values \
                and isinstance(value, float):
            _put(doc, column, value)
    for name, value in values.items():
        if name not in names:
            raise ValueError("the part has no parameter %s" % name)
        _put(doc, name, value)
    doc.params.evaluate_all()
    report = doc.rebuild()
    if not report.ok or doc.shape is None:
        raise ValueError("%s does not build: %s" % (
            size, report.errors[0][1] if report.errors else "it is empty"))
    return doc


def _put(doc: Any, name: str, value: float) -> None:
    from . import modelparams

    modelparams.set_expression(doc, name, modelparams.number(value))


def parameter_names(doc: Any) -> List[str]:
    """What a column can set: the part's own parameters, and every
    dimension that is not only measured."""
    from . import modelparams

    names = list(doc.params.names())
    return names + [m.name for m in modelparams.collect(doc)
                    if not m.reference and m.name not in names]


def problems(fam: PartFamily, names: Optional[Sequence[str]] = None,
             features: Optional[Sequence[str]] = None) -> List[str]:
    """What is wrong with a table, in words for the user; with the
    parameters and features of its backbone, what does not fit it too."""
    out = []
    seen: Dict[str, int] = {}
    for n, row in enumerate(fam.rows, 1):
        size = str(row.get("size", ""))
        if not size:
            out.append("Row %d has no size." % n)
        elif size in seen:
            out.append("Rows %d and %d are both %s." % (seen[size], n, size))
        seen.setdefault(size, n)
    for column in fam.choose:
        if column != "size" and column not in fam.columns:
            out.append("There is no column %s to choose by." % column)
    for free in fam.free:
        if names is not None and free.name not in names:
            out.append("The part has no parameter %s." % free.name)
        ok = True
        for limit in (free.least, free.most):
            if isinstance(limit, str) and limit not in fam.columns:
                out.append("There is no column %s." % limit)
                ok = False
        for row in fam.rows if ok else ():
            try:
                least, most = free.limits(row)
            except (TypeError, ValueError):
                out.append("%s: the limits of %s have to be numbers."
                           % (row["size"], free.name))
                continue
            if least > most:
                out.append("%s: the least %s, %g, is more than the most, %g."
                           % (row["size"], free.name, least, most))
    order = fam.order_column()
    held: Dict[str, str] = {}
    for row in fam.rows if order else ():
        number = str(row.get(order, "")).strip()
        if number and number in held:
            out.append("%s and %s have the same order number, %s."
                       % (held[number], row["size"], number))
        held.setdefault(number, str(row["size"]))
    for column in fam.columns:
        if column.startswith(ON) and features is not None \
                and column[len(ON):] not in features:
            out.append("The part has no feature %s." % column[len(ON):])
        elif names is not None and column in names:
            for row in fam.rows:
                if not isinstance(row.get(column), float):
                    out.append("%s: %s has to be a number."
                               % (row["size"], column))
    return out


def check(fam: PartFamily, build: bool = True,
          step: Any = None) -> List[str]:
    """Everything wrong with a family and its backbone, every size built
    once.  ``step`` is called with how many are done and may say True to
    stop there."""
    from .document import Document

    if not os.path.exists(fam.backbone):
        return ["Its part %s is missing." % os.path.basename(fam.backbone)]
    try:
        doc = Document.load(fam.backbone, build=False)
    except Exception as exc:                            # noqa: BLE001
        return ["Its part %s cannot be read: %s" % (
            os.path.basename(fam.backbone), exc)]
    if not fam.rows:
        return ["It has no sizes."]
    out = problems(fam, parameter_names(doc), [f.name for f in doc.features])
    if out or not build:
        return out
    for n, row in enumerate(fam.rows):
        if step is not None and step(n):
            break
        try:
            make(fam, row["size"])
        except Exception as exc:                        # noqa: BLE001
            words = str(exc)
            out.append((words[:1].upper() + words[1:]).rstrip(".") + ".")
    return out


# ------------------------------------------------------- the user's own

def beside(part_path: str) -> Optional[PartFamily]:
    """The family a part is the backbone of, when it is one."""
    path = os.path.splitext(part_path or "")[0] + ".csv"
    try:
        return read(path) if part_path and os.path.exists(path) \
            and _table(path) is not None else None
    except (OSError, ValueError, csv.Error):
        return None


def file(fam: PartFamily, part_path: str, folder: str) -> PartFamily:
    """A family put in a library folder of the user's: the part as its
    backbone and the table beside it, in the folder of its category.
    Filed again, it takes the place of the one it was."""
    from . import libsearch

    category = libsearch.shelf(fam.category)
    stem = re.sub(r"[^\w. -]+", "-", fam.name).strip(" .-")
    if not stem:
        raise ValueError("The family needs a name.")
    target = os.path.join(folder, *category.split("/"))
    part = os.path.join(target, stem + ".icpart")
    table = os.path.join(target, stem + ".csv")

    def same(a: str, b: str) -> bool:
        return os.path.normcase(os.path.abspath(a)) \
            == os.path.normcase(os.path.abspath(b))

    before = beside(part)
    # A neighbouring inventory CSV may even start with "size". Parsing
    # supplies a fallback ID, so require the ID actually written by file().
    if os.path.exists(table):
        with open(table, encoding="utf-8-sig", errors="replace") as stream:
            identified = before is not None and any(
                line.strip() == "# id: " + before.id for line in stream)
        if not identified:
            raise ValueError("There is another %s in that folder already. Give "
                             "the family another name." % (stem + ".csv"))
    if before is None and not same(part_path, part) and os.path.exists(part):
        raise ValueError("There is another %s in that folder already. Give "
                         "the family another name." % stem)
    if before is not None and fam.id != before.id:
        if fam.id:
            raise ValueError("There is another family %s in that folder "
                             "already. Give this one another name." % stem)
        fam.id = before.id
    base = fam.id or re.sub(r"[\W_]+", "-", stem.lower()).strip("-") or stem
    taken = {f.id for f in library(fresh=True) if not same(f.path, table)
             and not same(f.backbone, part_path)}
    fam.id, n = base, 2
    while fam.id in taken:
        fam.id, n = "%s-%d" % (base, n), n + 1
    fam.category = category
    os.makedirs(target, exist_ok=True)
    if not same(part_path, part):
        shutil.copy2(part_path, part)
    write(fam, table)
    libsearch.list_family(folder, fam, table)
    library(fresh=True)
    return read(table)
