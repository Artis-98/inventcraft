"""Parameters taken from another file: Inventor's linked parameters.

A design's master numbers live in one part, assembly or CSV, and every
file that needs them links to them.  A linked parameter reads like any
other and is changed only where it comes from: when that file is saved
with a new value, whatever links to it follows at its next rebuild, and a
body built from the old value is not used again (``stamp``).

The parameter keeps the value it last had, so a file sent on without the
one it links to still builds, and says what it could not read.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import fileformat

SOURCES = (".icpart", ".icasm", ".csv")
FILTER = "Parts, assemblies and CSV (*.icpart *.icasm *.csv)"

# (path key) -> (mtime, the files it links to)
_LINKS: Dict[str, Tuple[float, List[str]]] = {}
# (path key) -> (stamp, {name: (value, unit, comment)})
_VALUES: Dict[str, Tuple[Any, Dict[str, Tuple[float, str, str]]]] = {}


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _base(doc) -> str:
    path = getattr(doc, "path", "") or ""
    return os.path.dirname(os.path.abspath(path)) if path else ""


def resolved(doc, file: str) -> str:
    return fileformat.find_moved(file, _base(doc))


def linked(doc) -> List[Any]:
    """The document's linked parameters."""
    return [p for p in doc.params if p.link_file]


def files(doc) -> List[str]:
    """The files it takes parameters from, as they are written in it."""
    return list(dict.fromkeys(p.link_file for p in linked(doc)))


# ------------------------------------------------------------- the file

def links_in(path: str, sure: bool = False) -> List[str]:
    """The files a file on disk takes parameters from, whole paths; read
    once and kept until it changes.  One that cannot be read has none, or
    with ``sure`` raises what stood in the way."""
    if not path.lower().endswith((".icpart", ".icasm")):
        return []
    key = _key(path)
    try:
        at = fileformat.looked_up(("time", path),
                                  lambda: os.path.getmtime(path))
        hit = _LINKS.get(key)
        if hit is not None and hit[0] == at:
            return hit[1]
        base = os.path.dirname(os.path.abspath(path))
        out = [fileformat.find_moved(r["path"], base)
               for r in fileformat.peek(path).references
               if isinstance(r, dict)
               and r.get("kind") in ("parameters", "mirror", "derive")]
    except Exception:                                   # noqa: BLE001
        if sure:
            raise
        return []
    _LINKS[key] = (at, out)
    return out


def chain(path: str, sure: bool = False) -> List[str]:
    """Every file whose numbers a file reads, all the way back; ``sure``
    as for links_in."""
    out: List[str] = []
    seen = {_key(path)}
    todo = list(links_in(path, sure))
    while todo:
        here = todo.pop(0)
        if _key(here) in seen:
            continue
        seen.add(_key(here))
        out.append(here)
        todo += links_in(here, sure)
    return out


def stamp(path: str):
    """What a file's body goes by: when it was written, and when each
    file it takes parameters from was.  Raises OSError when it is gone."""
    at = os.path.getmtime(path)
    more = []
    for other in chain(path):
        try:
            more.append(os.path.getmtime(other))
        except OSError:
            more.append(0.0)
    return (at, *more) if more else at


def values(path: str, seen: Iterable[str] = ()
           ) -> Dict[str, Tuple[float, str, str]]:
    """{name: (value, unit, comment)} of every parameter a file offers,
    the ones somebody named first."""
    key = _key(path)
    at = stamp(path)
    hit = _VALUES.get(key)
    if hit is not None and hit[0] == at:
        return hit[1]
    seen = set(seen) | {key}
    low = path.lower()
    out: Dict[str, Tuple[float, str, str]] = {}
    if low.endswith(".csv"):
        from . import paramcsv
        from .params import ParameterTable

        class Sheet:
            params = ParameterTable()
        sheet = Sheet()
        sheet.params = ParameterTable()
        with open(path, encoding="utf-8-sig") as fp:
            text = fp.read()
        report = paramcsv.import_text(sheet, text)
        if not len(sheet.params) and report.refused:
            raise ValueError(report.refused[0])
        doc = sheet
    elif low.endswith(".icasm"):
        from .assembly import AssemblyDocument
        doc = AssemblyDocument.load(path)
    else:
        from .document import Document
        doc = Document.load(path, build=False)
    if not low.endswith(".csv"):
        refresh(doc, seen)
    for p in doc.params:
        if not p.error:
            out[p.name] = (p.value, p.unit, p.comment)
    if hasattr(doc, "model_parameters"):
        for m in doc.model_parameters():
            if m.name and not m.error and m.name not in out:
                out[m.name] = (m.value, m.unit, m.comment or m.label)
    _VALUES[key] = (at, out)
    return out


# --------------------------------------------------------- the document

def _text(value: float, unit: str) -> str:
    """A value as an expression, in the units values are worked out in."""
    return "%.12g deg" % value if unit == "deg" else "%.12g" % value


def link(doc, path: str, names: Optional[Iterable[str]] = None,
         prefix: str = "") -> List[str]:
    """Link parameters from a file: those named, else every user
    parameter it has.  One already here under the same name and linked
    is linked again; one that is not is refused.  The names they have
    here."""
    path = os.path.abspath(path)
    if not path.lower().endswith(SOURCES):
        raise ValueError("parameters are linked from a part, an assembly "
                         "or a CSV file")
    if not os.path.isfile(path):
        raise ValueError("no such file: %s" % path)
    own = getattr(doc, "path", "") or ""
    if own and (_key(own) == _key(path) or _key(own) in {
            _key(p) for p in chain(path)}):
        raise ValueError("%s takes parameters from this file, so the two "
                         "would wait on each other" % os.path.basename(path)
                         if _key(own) != _key(path) else
                         "a file cannot link to itself")
    offered = values(path)
    wanted = list(names) if names is not None else user_names(path)
    if not wanted:
        raise ValueError("%s has no parameters to link"
                         % os.path.basename(path))
    missing = [n for n in wanted if n not in offered]
    if missing:
        raise ValueError("%s has no parameter %s" % (
            os.path.basename(path), ", ".join(missing)))
    held = fileformat.relative_path(path, _base(doc)) if _base(doc) \
        else path.replace(os.sep, "/")
    taken = set(doc.params.names())
    if hasattr(doc, "model_parameters"):
        from .modelparams import taken_names
        taken |= set(taken_names(doc))
    clash = [prefix + n for n in wanted if prefix + n in taken and not (
        prefix + n in doc.params and doc.params[prefix + n].link_file)]
    if clash:
        raise ValueError("%s: already a parameter here; rename it, or link "
                         "with a prefix" % ", ".join(clash))
    made = []
    for name in wanted:
        value, unit, comment = offered[name]
        here = prefix + name
        if here in doc.params:
            p = doc.params[here]
            p.expression, p.unit = _text(value, unit), unit
        else:
            p = doc.params.add(here, _text(value, unit), unit, comment)
        p.link_file, p.link_name, p.link_error = held, name, ""
        made.append(here)
    doc.params.evaluate_all()
    doc.modified = True
    return made


def user_names(path: str) -> List[str]:
    """The parameters of a file somebody named, for a link to all."""
    low = path.lower()
    if low.endswith(".csv"):
        return list(values(path))
    held = fileformat.read(path).geometry or {}
    return [p["name"] for p in held.get("parameters") or []
            if p.get("name") in values(path)]


def unlink(doc, names: Optional[Iterable[str]] = None) -> List[str]:
    """Let linked parameters go: ordinary ones, at the value they have."""
    wanted = set(names) if names is not None else None
    out = []
    for p in linked(doc):
        if wanted is None or p.name in wanted:
            p.link_file = p.link_name = p.link_error = ""
            out.append(p.name)
    if out:
        doc.modified = True
    return out


def refresh(doc, seen: Iterable[str] = ()) -> List[str]:
    """Bring linked parameters up to their files; what changed.  One that
    cannot be read keeps its value and says why (``link_error``)."""
    held = linked(doc)
    if not held:
        return []
    seen = set(seen)
    own = getattr(doc, "path", "") or ""
    if own:
        seen.add(_key(own))
    changed = []
    for file in files(doc):
        path = resolved(doc, file)
        mine = [p for p in held if p.link_file == file]
        problem, offered = "", {}
        if _key(path) in seen:
            problem = "%s takes its parameters from here" % \
                os.path.basename(file)
        else:
            try:
                offered = values(path, seen)
            except OSError:
                problem = "%s is not there" % os.path.basename(file)
            except Exception as exc:                    # noqa: BLE001
                problem = "%s cannot be read: %s" % (os.path.basename(file),
                                                     exc)
        for p in mine:
            if problem:
                p.link_error = problem
                continue
            if p.link_name not in offered:
                p.link_error = "%s has no parameter %s any more" % (
                    os.path.basename(file), p.link_name)
                continue
            p.link_error = ""
            value, unit, _comment = offered[p.link_name]
            text = _text(value, unit)
            if p.expression != text or p.unit != unit:
                p.expression, p.unit = text, unit
                changed.append(p.name)
    if changed:
        doc.params.evaluate_all()
        doc.modified = True
    return changed


def stale(doc) -> bool:
    """Whether a linked file says something else than is held here, or
    the part it is the mirror image of was written since."""
    if mirrored(doc) and not doc.as_built():
        return True
    for p in linked(doc):
        try:
            got = values(resolved(doc, p.link_file)).get(p.link_name)
        except Exception:                               # noqa: BLE001
            continue
        if got is not None and _text(got[0], got[1]) != p.expression:
            return True
    return False


def problems(doc) -> List[str]:
    return ["parameter %s: %s, so it keeps %s" % (p.name, p.link_error,
                                                  p.expression)
            for p in linked(doc) if p.link_error]


_TROUBLE: Dict[str, Tuple[Any, List[str]]] = {}


def trouble_in(path: str) -> List[str]:
    """What is wrong with the links of a file on disk, without opening it
    as a document: for a check on what holds it."""
    if not links_in(path):
        return []
    try:
        key, at = _key(path), stamp(path)
        hit = _TROUBLE.get(key)
        if hit is not None and hit[0] == at:
            return hit[1]
        base = os.path.dirname(os.path.abspath(path))
        out = []
        for raw in fileformat.read(path).geometry.get("parameters") or []:
            held = raw.get("linked") or {}
            file, name = str(held.get("file", "")), held.get("name", "")
            if not file:
                continue
            short = os.path.basename(file)
            try:
                there = name in values(fileformat.find_moved(file, base))
                said = "" if there else "%s has no parameter %s any more" % (
                    short, name)
            except OSError:
                said = "%s is not there" % short
            except Exception as exc:                    # noqa: BLE001
                said = "%s cannot be read: %s" % (short, exc)
            if said:
                out.append("parameter %s: %s" % (raw.get("name", name),
                                                 said))
    except Exception:                                   # noqa: BLE001
        return []
    _TROUBLE[key] = (at, out)
    return out


def rebase(doc, new_path: str) -> None:
    """Keep the links pointing at the same files when the document is
    saved, the first time or somewhere else."""
    new_base = os.path.dirname(os.path.abspath(new_path))
    old = _base(doc)
    if old and os.path.normcase(old) == os.path.normcase(new_base):
        return

    from . import derive

    def seen_from_there(file: str) -> str:
        full = file if os.path.isabs(file) or not old else \
            os.path.normpath(os.path.join(old, file))
        return fileformat.relative_path(full, new_base)
    for p in linked(doc):
        p.link_file = seen_from_there(p.link_file)
    for f in mirrored(doc):
        f.mirror_of = seen_from_there(f.mirror_of)
    for f in derive.derived(doc):
        f.source = seen_from_there(f.source)


def mirrored(doc) -> List[Any]:
    """Its bodies that are the mirror image of another part's."""
    return [f for f in getattr(doc, "features", ())
            if getattr(f, "mirror_of", "")]


def references(doc) -> List[Dict[str, str]]:
    """For the file's manifest: what it takes parameters from."""
    from . import derive
    return [{"path": f, "name": os.path.basename(f), "kind": "parameters"}
            for f in files(doc)] + [
        {"path": f.mirror_of, "name": os.path.basename(f.mirror_of),
         "kind": "mirror"} for f in mirrored(doc)] + [
        {"path": f.source, "name": os.path.basename(f.source),
         "kind": "derive"} for f in derive.derived(doc)]
