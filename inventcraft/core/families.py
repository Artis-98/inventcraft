"""Part families: one part, and a table of the sizes it comes in.

A family is two files beside each other with the same name:

    <id>.icpart   the backbone, an ordinary part whose parameters are the
                  dimensions that vary
    <id>.csv      the table, one row per size

The table starts with ``# key: value`` lines as the standard library's do
(stdlib.py): id, name, standard, category, source, licence, and

    # choose: bore, mounting     the columns the user picks by, in order
    # free: stroke 10 2000 1     a value of the user's own: least, most and
                                 step, or the names of columns that hold
                                 the least and the most of each size; one
                                 line per value

and then a header and the rows.  The first column is ``size``, a name no
other row has.  Every other column is one of

    a parameter of the backbone       its value in millimetres or degrees
    on:<feature name>                 1 where the feature is there, 0 where
                                      it is suppressed
    prop:<property>                   a property of the part, such as
                                      prop:Stock Number for an order number
    anything else                     only to choose by or to look up

Making a size is opening the backbone, putting the row in and saving it
under another name, so the part made is an ordinary part.
"""
from __future__ import annotations

import csv
import glob
import os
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


def read(path: str) -> PartFamily:
    meta: Dict[str, str] = {}
    free: List[Free] = []
    body: List[str] = []
    with open(path, encoding="utf-8-sig", newline="") as fp:
        for line in fp:
            if not body and line.startswith("#"):
                key, _, value = line[1:].partition(":")
                key, value = key.strip(), value.strip()
                if key == "free":
                    words = value.split()
                    if len(words) not in (3, 4):
                        raise ValueError(
                            "%s: free needs a name, a least and a most"
                            % os.path.basename(path))
                    free.append(Free(words[0], _value(words[1]),
                                     _value(words[2]),
                                     float(words[3]) if len(words) > 3
                                     else 0.0))
                elif value:
                    meta[key] = value
            elif line.strip():
                body.append(line)
    reader = csv.reader(body)
    header = [h.strip() for h in next(reader, [])]
    if not header or header[0] != "size":
        raise ValueError("%s: the first column has to be size"
                         % os.path.basename(path))
    rows = []
    for line in reader:
        if len(line) != len(header):
            raise ValueError("%s: %s has %d values for %d columns" % (
                os.path.basename(path), line[0], len(line), len(header)))
        row = {h: (v.strip() if h == "size" or h.startswith(PROP)
                   else _value(v)) for h, v in zip(header, line)}
        rows.append(row)
    if len({row["size"] for row in rows}) != len(rows):
        raise ValueError("%s: two rows have the same size"
                         % os.path.basename(path))
    stem = os.path.splitext(os.path.basename(path))[0]
    choose = [c.strip() for c in meta.get("choose", "size").split(",")
              if c.strip()]
    return PartFamily(meta.get("id", stem), meta.get("name", stem),
                      meta.get("standard", ""), meta.get("category", ""),
                      meta.get("source", ""), meta.get("licence", ""),
                      choose, free, header[1:], rows, os.path.abspath(path))


def shipped() -> List[PartFamily]:
    """The families InventCraft comes with (inventcraft/stdlib/families)."""
    from . import stdlib

    return [read(p) for p in sorted(glob.glob(
        os.path.join(stdlib.folder(), "families", "*.csv")))]


def make(fam: PartFamily, size: str,
         values: Optional[Dict[str, float]] = None) -> Any:
    """The part for a size: the backbone with the row put in, built.
    ``values`` are the free ones, each inside its limits."""
    from .document import Document

    row = fam.row(size)
    values = dict(values or {})
    doc = Document.load(fam.backbone)
    names = set(doc.params.names())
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
        doc.params.set_expression(free.name, repr(value))
    if values:
        raise KeyError("%s has no free value %s"
                       % (fam.name, ", ".join(sorted(values))))
    by_name = {f.name: f for f in doc.features}
    for column in fam.columns:
        value = row[column]
        if column.startswith(ON):
            by_name[column[len(ON):]].suppressed = not value
        elif column.startswith(PROP):
            doc.properties[column[len(PROP):]] = value
        elif column in names and isinstance(value, float):
            doc.params.set_expression(column, repr(value))
    doc.params.evaluate_all()
    doc.rebuild()
    return doc


def problems(fam: PartFamily, names: Sequence[str],
             features: Sequence[str]) -> List[str]:
    """What is wrong with a table for a backbone with these parameters and
    features, in words for the user."""
    out = []
    for column in fam.choose:
        if column != "size" and column not in fam.columns:
            out.append("There is no column %s to choose by." % column)
    for free in fam.free:
        if free.name not in names:
            out.append("The part has no parameter %s." % free.name)
        for limit in (free.least, free.most):
            if isinstance(limit, str) and limit not in fam.columns:
                out.append("There is no column %s." % limit)
    for column in fam.columns:
        if column.startswith(ON) and column[len(ON):] not in features:
            out.append("The part has no feature %s." % column[len(ON):])
    return out
