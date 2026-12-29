"""A product datasheet: one page that says what a part or an assembly
is, for a customer, a supplier or the shop wall.

Its name and part number, a picture, what it is made of, its size and
mass, the parameters that define it (the user parameters, with their
comments and tolerances), and for an assembly what is in it.  Built as
HTML, which the window prints to PDF (and which reads as it is in a
browser).
"""
from __future__ import annotations

import html
import os
from typing import Any, Dict, List, Optional

from . import kernel


def _esc(v: Any) -> str:
    return html.escape(str(v))


def facts(doc) -> Dict[str, Any]:
    props = dict(getattr(doc, "properties", {}) or {})
    out: Dict[str, Any] = {
        "title": props.get("Title") or getattr(doc, "title", "") or
        os.path.splitext(os.path.basename(getattr(doc, "path", "") or
                                          "Untitled"))[0],
        "part_number": props.get("Part Number", "")
        or props.get("PartNumber", ""),
        "description": props.get("Description", ""),
        "material": getattr(doc, "material", ""),
        "vendor": props.get("Vendor", ""),
        "revision": props.get("Revision", ""),
        "author": props.get("Author", ""),
    }
    shape = getattr(doc, "shape", None)
    if shape is not None:
        box = kernel.bounding_box(shape)
        out["size"] = tuple(box[k + 3] - box[k] for k in range(3))
        try:
            mp = doc.mass_properties()
            out["mass_g"] = mp.get("mass_g")
            if "contents_g" in mp:
                out["contents"] = (mp["contents"], mp["contents_g"])
        except Exception:                               # noqa: BLE001
            pass
    params = []
    table = getattr(doc, "params", None)
    tols = getattr(doc, "tolerances", {}) or {}
    for p in (table or []):
        params.append((p.name, p.value, p.unit, tols.get(p.name, ""),
                       p.comment))
    out["parameters"] = params
    return out


def _parts(doc, library=None) -> List[List[str]]:
    from . import bom
    try:
        rows = bom.rows_for(doc, doc.base_dir or "", library, recurse=True)
    except Exception:                                   # noqa: BLE001
        return []
    out = []
    for r in rows:
        out.append([str(r.quantity), r.part_number or "",
                    getattr(r, "description", "") or "",
                    getattr(r, "material", "") or ""])
    return out


def build_html(doc, picture: str = "", library=None,
               company: str = "") -> str:
    """The datasheet as an HTML page; ``picture`` a PNG beside it."""
    f = facts(doc)
    rows = []

    def row(label, value):
        if value not in (None, "", ()):
            rows.append("<tr><th width=130>%s</th><td>%s</td></tr>" % (
                _esc(label), _esc(value)))
    row("Part number", f["part_number"])
    row("Revision", f["revision"])
    row("Material", f["material"])
    if f.get("size"):
        row("Size", "%.1f x %.1f x %.1f mm" % f["size"])
    if f.get("mass_g") is not None:
        mass = f["mass_g"]
        row("Mass", "%.1f g" % mass if mass < 1000 else "%.3f kg"
            % (mass / 1000.0))
    if f.get("contents"):
        row("Holds", "%s, %.0f g" % f["contents"])
    row("Vendor", f["vendor"])
    params = "".join(
        "<tr><td>%s</td><td class=n>%s %s</td><td>%s</td><td>%s</td></tr>"
        % (_esc(n), _esc("%.4g" % v), _esc(u), _esc(t), _esc(c))
        for n, v, u, t, c in f["parameters"])
    parts = ""
    if getattr(doc, "occurrences", None) is not None:
        listed = _parts(doc, library)
        if listed:
            parts = ("<h2>What is in it</h2><table class=list cellpadding=4 cellspacing=0><tr><th>Qty"
                     "</th><th>Part number</th><th>Description</th><th>"
                     "Material</th></tr>%s</table>" % "".join(
                         "<tr>%s</tr>" % "".join("<td>%s</td>" % _esc(c)
                                                 for c in r)
                         for r in listed))
    # the picture across the page's width, the facts under it
    picture_html = ('<img src="%s" width="560">' % _esc(
        os.path.basename(picture))) if picture else ""
    return """<!doctype html><html><head><meta charset="utf-8">
<title>%(title)s</title><style>
body { font-family: Segoe UI, Arial, sans-serif; color: #1b2128;
       margin: 18mm; }
h1 { font-size: 22pt; margin: 0; }
.sub { color: #5d6977; font-size: 11pt; margin: 2pt 0 12pt; }
h2 { font-size: 13pt; margin: 16pt 0 6pt; border-bottom: 1px solid #c8ced5; }
table { border-collapse: collapse; font-size: 11pt; }
th { text-align: left; color: #5d6977; font-weight: normal;
     padding: 2pt 12pt 2pt 0; }
td { padding: 2pt 12pt 2pt 0; }
td.n { text-align: right; }
table.list td, table.list th { border-bottom: 1px solid #e4e7eb; }
.foot { margin-top: 18pt; font-size: 8pt; color: #8a95a1; }
</style></head><body>
<h1>%(title)s</h1>
<div class=sub>%(description)s</div>
<div>%(picture)s</div>
<h2>Facts</h2>
<table cellpadding=4 cellspacing=0>%(rows)s</table>
%(params)s
%(parts)s
<div class=foot>%(company)s</div>
</body></html>""" % {
        "title": _esc(f["title"]), "description": _esc(f["description"]),
        "picture": picture_html, "rows": "".join(rows),
        "params": ("<h2>Parameters</h2><table class=list cellpadding=4 cellspacing=0><tr><th width=130>Name</th>"
                   "<th width=110>Value</th><th width=110>Tolerance</th>"
                   "<th>About</th></tr>%s"
                   "</table>" % params) if params else "",
        "parts": parts, "company": _esc(company)}


def write(doc, path: str, picture: str = "", library=None,
          company: str = "") -> str:
    """The datasheet as an .html file beside its picture."""
    text = build_html(doc, picture, library, company)
    with open(path, "w", encoding="utf-8") as fp:
        fp.write(text)
    return path
