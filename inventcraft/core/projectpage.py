"""The project page: a folder of parts, on one page anybody can open.

One HTML file, written into the project's folder: a picture, what the
project is, what it is made of, every document with its picture, the PDFs
and manuals beside them, and what is still being discussed.  Everything on
it is inside it, so it can be sent on its own, printed, or put on a
website; links go to files next to it.  It holds no scripts, loads nothing
from anywhere, and names no folder of the computer it was made on.
"""

from __future__ import annotations

import base64
import html
import os
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import bom, fileformat

PAGE_NAME = "Project Page.html"
SKIP = {"oldversions", ".icversions", ".git", "__pycache__", "templates",
        "publish"}
MOST = 500                      # files looked at; past it the page says so
KINDS = (("Assemblies", fileformat.ASSEMBLY), ("Parts", fileformat.PART),
         ("Drawings", fileformat.DRAWING), ("Machining", fileformat.CAM))
PAPERS = (".pdf", ".html", ".htm")


@dataclass
class Item:
    """One file the page shows."""

    path: str = ""              # from the page's folder, with /
    name: str = ""
    kind: str = ""
    picture: Optional[bytes] = None
    facts: List[str] = field(default_factory=list)
    comments: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class Contents:
    items: List[Item] = field(default_factory=list)
    papers: List[str] = field(default_factory=list)
    main: str = ""              # the top assembly's path, "" for none
    more: int = 0               # files there was no room for


def look(folder: str) -> Contents:
    """What is in a project's folder, read from the files as they are
    saved."""
    out = Contents()
    held: Dict[str, set] = {}
    count = 0
    for root, folders, files in os.walk(folder):
        folders[:] = sorted(d for d in folders
                            if d.lower() not in SKIP and d[:1] != ".")
        for name in sorted(files, key=str.lower):
            full = os.path.join(root, name)
            relative = os.path.relpath(full, folder).replace(os.sep, "/")
            if name.lower().endswith(PAPERS):
                if name != PAGE_NAME:
                    out.papers.append(relative)
                continue
            kind = next((k for _label, k in KINDS
                         if fileformat.is_type(name, k)), "")
            if not kind:
                continue
            count += 1
            if count > MOST:
                out.more += 1
                continue
            item = _item(full, relative, kind)
            out.items.append(item)
            if kind == fileformat.ASSEMBLY:
                held[full] = _components(full)
    # the top assembly is one no other holds; of several, the fullest
    inside = {os.path.normcase(p) for own, parts in held.items()
              for p in parts if os.path.normcase(p) != os.path.normcase(own)}
    tops = [p for p in held if os.path.normcase(p) not in inside] or \
        list(held)
    if tops:
        out.main = max(tops, key=lambda p: len(held[p]))
    return out


def _item(full: str, relative: str, kind: str) -> Item:
    item = Item(path=relative, kind=kind,
                name=os.path.splitext(os.path.basename(full))[0],
                picture=fileformat.thumbnail_of(full))
    try:
        data = fileformat.read(full).geometry
    except Exception:
        item.facts.append("cannot be read")
        return item
    held = data.get("properties") or {}
    if kind == fileformat.DRAWING:
        number = sum(1 for s in data.get("sheets") or []
                     if not s.get("suppressed"))
        item.facts.append("%d sheet%s" % (number, "" if number == 1 else "s"))
    if held.get("Description"):
        item.facts.append(str(held["Description"]))
    if kind == fileformat.PART and data.get("material") not in (
            None, "", "Generic"):
        item.facts.append(str(data["material"]))
    if held.get("Revision"):
        item.facts.append("Rev %s" % held["Revision"])
    item.comments = [c for c in data.get("comments") or []
                     if isinstance(c, dict) and not c.get("done")]
    return item


def _components(path: str) -> List[str]:
    try:
        refs = fileformat.read(path).manifest.references
    except Exception:
        return []
    out = []
    for raw in refs or []:
        try:
            found = fileformat.ComponentRef.from_dict(raw).resolve(
                os.path.dirname(path))
        except Exception:
            found = None
        if found:
            out.append(os.path.abspath(found))
    return out


def parts_of(path: str, library=None) -> List[bom.Row]:
    """The parts list of the top assembly, its sub-assemblies opened up."""
    if not path:
        return []
    from .assembly import AssemblyDocument
    try:
        return bom.rows_for(AssemblyDocument.load(path),
                            os.path.dirname(path), library, recurse=True)
    except Exception:
        return []


# ------------------------------------------------------------------ writing

STYLE = """
:root{--ink:#16202c;--soft:#5d6b7a;--line:#dde4ec;--tint:#f3f6fa;
--accent:#1f6fd6;--paper:#fff}
@media(prefers-color-scheme:dark){:root{--ink:#e8edf3;--soft:#9aa8b7;
--line:#2c3744;--tint:#1c2530;--accent:#6aa9f5;--paper:#131a22}}
*{box-sizing:border-box}
body{margin:0;font:16px/1.55 "Segoe UI",system-ui,sans-serif;
color:var(--ink);background:var(--paper)}
main{max-width:1080px;margin:0 auto;padding:40px 24px 64px}
h1{font-size:clamp(28px,5vw,44px);line-height:1.1;margin:0 0 8px;
text-wrap:balance}
h2{font-size:20px;margin:48px 0 14px;padding-top:14px;
border-top:2px solid var(--ink)}
h3{font-size:14px;color:var(--soft);font-weight:600;margin:24px 0 10px}
.when{color:var(--soft);margin:0 0 24px}
.hero{width:100%;max-height:560px;object-fit:contain;background:#fff;
border:1px solid var(--line);border-radius:6px;margin:8px 0 20px}
.about{max-width:68ch;white-space:pre-line}
.wide{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th{text-align:left;font-size:13px;color:var(--soft);font-weight:600}
th,td{padding:8px 14px 8px 0;border-bottom:1px solid var(--line);
vertical-align:top}
.n{text-align:right;padding-right:20px;width:1%}
.files{display:grid;gap:16px;
grid-template-columns:repeat(auto-fill,minmax(170px,1fr))}
.files a{color:inherit;text-decoration:none;border:1px solid var(--line);
border-radius:6px;overflow:hidden;display:block}
.files a:hover,.files a:focus{border-color:var(--accent)}
.files img{width:100%;aspect-ratio:1;object-fit:contain;
background:#fff;display:block}
.files span{display:block;padding:8px 10px 10px;overflow-wrap:anywhere}
.files small{display:block;color:var(--soft)}
ul{padding-left:20px}a{color:var(--accent)}
.said{border-left:3px solid var(--accent);padding:2px 0 2px 14px;
margin:0 0 16px;max-width:68ch}
.said small{color:var(--soft)}
footer{margin-top:56px;color:var(--soft);font-size:14px}
@media print{main{padding:0}.files a{break-inside:avoid}}
"""


def _e(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _link(relative: str) -> str:
    return urllib.parse.quote(relative)


def _data(picture: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(picture).decode(
        "ascii")


def render(title: str, about: str, contents: Contents,
           rows: List[bom.Row] = (), hero: Optional[bytes] = None,
           comments: bool = True, files: bool = True) -> str:
    """The page as text."""
    out = ["<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
           "<meta name=\"viewport\" content=\"width=device-width, "
           "initial-scale=1\"><title>%s</title><style>%s</style></head>"
           "<body><main>" % (_e(title), STYLE)]
    out.append("<h1>%s</h1><p class=\"when\">%s</p>" % (
        _e(title), time.strftime("%Y-%m-%d")))
    if hero is None and contents.main:
        name = os.path.basename(contents.main)
        hero = next((i.picture for i in contents.items
                     if i.path.rsplit("/", 1)[-1] == name), None)
    if hero:
        out.append("<img class=\"hero\" alt=\"%s\" src=\"%s\">" % (
            _e(title), _data(hero)))
    if about.strip():
        out.append("<p class=\"about\">%s</p>" % _e(about.strip()))

    if rows:
        shown = [(k, label) for k, label in (
            ("description", "Description"), ("material", "Material"),
            ("mass", "Mass")) if any(r.value(k) for r in rows)]
        out.append("<h2>Parts list</h2><div class=\"wide\"><table><tr>"
                   "<th class=\"n\">Item</th><th class=\"n\">Qty</th>"
                   "<th>Part number</th>%s</tr>" % "".join(
                       "<th>%s</th>" % label for _k, label in shown))
        for r in rows:
            out.append("<tr><td class=\"n\">%d</td><td class=\"n\">%d</td>"
                       "<td>%s</td>%s</tr>" % (
                           r.item, r.quantity, _e(r.part_number), "".join(
                               "<td>%s</td>" % _e(r.value(k))
                               for k, _label in shown)))
        out.append("</table></div>")

    if contents.papers:
        out.append("<h2>Documents</h2><ul>%s</ul>" % "".join(
            "<li><a href=\"%s\">%s</a></li>" % (_link(p), _e(p))
            for p in contents.papers))

    if files and contents.items:
        out.append("<h2>Files</h2>")
        for label, kind in KINDS:
            group = [i for i in contents.items if i.kind == kind]
            if not group:
                continue
            out.append("<h3>%s</h3><div class=\"files\">" % label)
            for i in group:
                picture = ("<img alt=\"\" loading=\"lazy\" src=\"%s\">"
                           % _data(i.picture) if i.picture else "")
                out.append("<a href=\"%s\">%s<span>%s<small>%s</small></span>"
                           "</a>" % (_link(i.path), picture, _e(i.name),
                                     _e(" \u00b7 ".join(i.facts))))
            out.append("</div>")
        if contents.more:
            out.append("<p>And %d more files.</p>" % contents.more)

    said = [(i, c) for i in contents.items for c in i.comments]
    if comments and said:
        out.append("<h2>Open comments</h2>")
        for item, c in said:
            answers = "".join(
                "<br><small>%s:</small> %s" % (_e(r.get("by")),
                                               _e(r.get("text")))
                for r in c.get("replies") or [] if isinstance(r, dict))
            out.append("<div class=\"said\"><small>%s on %s</small><br>%s%s"
                       "</div>" % (_e(c.get("by") or "Someone"),
                                   _e(item.name), _e(c.get("text")), answers))
    out.append("<footer>Made with InventCraft</footer></main></body></html>")
    return "\n".join(out)


def write(folder: str, title: str = "", about: str = "",
          hero: Optional[bytes] = None, parts: bool = True,
          comments: bool = True, files: bool = True, library=None,
          path: str = "") -> str:
    """The page written into the project's folder; its path."""
    contents = look(folder)
    if not contents.items:
        raise ValueError("there are no InventCraft files in this folder yet")
    rows = parts_of(contents.main, library) if parts else []
    text = render(title or os.path.basename(os.path.abspath(folder)), about,
                  contents, rows, hero, comments, files)
    path = path or os.path.join(folder, PAGE_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path
