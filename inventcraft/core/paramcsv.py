"""A part's parameters as a CSV file, to edit in a spreadsheet and read
back in.

One row per parameter, user and model: name, kind (user or model), the
expression, the value it worked out to, unit, tolerance and comment.
Reading it back changes what differs: an expression, a tolerance, a
comment; a user parameter the file has and the part does not is added;
a model parameter's name must already be in the part (dimensions come
from sketches, not from a spreadsheet).  The value column is for
reading and is ignored coming back.  Each row that cannot be taken says
why; the others are taken.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any, List

COLUMNS = ["name", "kind", "expression", "value", "unit", "tolerance",
           "comment"]


@dataclass
class ImportReport:
    changed: List[str] = field(default_factory=list)
    added: List[str] = field(default_factory=list)
    refused: List[str] = field(default_factory=list)

    def lines(self) -> List[str]:
        out = []
        if self.added:
            out.append("Added %s" % ", ".join(self.added))
        if self.changed:
            out.append("Changed %s" % ", ".join(self.changed))
        out += ["Not taken: %s" % r for r in self.refused]
        return out or ["Nothing to change."]


def rows(doc: Any) -> List[List[str]]:
    from . import modelparams
    tol = getattr(doc, "tolerances", {}) or {}
    out = []
    for p in doc.params:
        out.append([p.name, "user", p.expression, "%.10g" % p.value, p.unit,
                    tol.get(p.name, ""), p.comment])
    try:
        model = doc.model_parameters()          # worked out, with values
    except Exception:                           # noqa: BLE001
        model = modelparams.collect(doc) if hasattr(doc, "features") else []
    for m in model:
        if not m.name:
            continue
        out.append([m.name, "model" if not m.reference else "driven",
                    m.expression, "%.10g" % m.value, m.unit,
                    tol.get(m.name, ""), m.comment])
    return out


def export_text(doc: Any) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for r in rows(doc):
        w.writerow(r)
    return buf.getvalue()


def export(doc: Any, path: str) -> int:
    text = export_text(doc)
    with open(path, "w", encoding="utf-8-sig", newline="") as fp:
        fp.write(text)
    return text.count("\n") - 1


def import_text(doc: Any, text: str) -> ImportReport:
    from . import modelparams
    report = ImportReport()
    sample = text.lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(sample.splitlines()[0] + "\n",
                                      delimiters=",;\t")
    except (csv.Error, IndexError):
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(sample), dialect=dialect)
    current = {r[0]: r for r in rows(doc)}
    for line in reader:
        name = (line.get("name") or "").strip()
        if not name:
            continue
        expr = (line.get("expression") or "").strip()
        tol = (line.get("tolerance") or "").strip()
        comment = (line.get("comment") or "").strip()
        unit = (line.get("unit") or "mm").strip() or "mm"
        try:
            if name not in current:
                if (line.get("kind") or "user").strip() != "user":
                    raise ValueError("%s is not a model parameter of this "
                                     "part" % name)
                doc.params.add(name, expr or "0", unit, comment)
                report.added.append(name)
            else:
                was = current[name]
                if was[1] == "driven" and expr and expr != was[2]:
                    raise ValueError("%s is driven: it measures the sketch"
                                     % name)
                did = False
                if expr and expr != was[2]:
                    doc.set_parameter(name, expr)
                    did = True
                if comment != was[6]:
                    if was[1] == "user":
                        doc.params[name].comment = comment
                    else:
                        m = modelparams.find(doc, name)
                        if m is not None:
                            m.set_comment(comment)
                    did = True
                if did:
                    report.changed.append(name)
            if tol != (getattr(doc, "tolerances", {}) or {}).get(name, ""):
                doc.set_tolerance(name, tol)
                if name not in report.changed and name not in report.added:
                    report.changed.append(name)
        except Exception as exc:                        # noqa: BLE001
            report.refused.append("%s: %s" % (name, exc))
    doc.modified = True
    return report


def import_file(doc: Any, path: str) -> ImportReport:
    with open(path, encoding="utf-8-sig") as fp:
        return import_text(doc, fp.read())
