"""A project under git, each document also kept as a folder of text.

An InventCraft file is a zip, so git can store it but not show or merge it.
In a project with this switched on, ``Bracket.icpart`` has a folder beside
it, ``Bracket.icpart.src``, holding the same thing as text: the settings in
``model.json``, one file for each feature, component, constraint and so on,
the pictures as pictures, and a ``README.md`` with the preview, the
parameters and the features, which GitHub shows by itself.  The folder is
what goes in git; the ``.icpart`` files are left out of it and made again
from the folders wherever the project is cloned or pulled.

Which of the two is right when they differ: the newer.  A save writes the
folder, so they agree; a pull or a checkout touches the folder, so it wins
and the file is made again from it the next time it is read, the old one
kept in OldVersions.  A folder with a merge conflict in it is never packed:
it says which file to settle.

What is only true of this machine, the recent list and which files have
been here, is in ``.inventcraft/local.json``, outside git.  It is how a
file deleted here is told from one that just came from somebody else.
"""
from __future__ import annotations

import json
import os
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import fileformat, finished

SUFFIX = ".src"
MODEL = "model.json"
README = "README.md"
LOCAL = ".inventcraft"
WIDE = 96                       # a value shorter than this stays on a line
# worked out from the model again, so not the design
DERIVED = ("cache.json",)
SKIP = ("OldVersions", ".icversions", ".git", LOCAL)
IGNORES = ["# InventCraft: the .src folders are the design, these are made "
           "from them"] + ["*" + e for e in sorted(
               fileformat.EXTENSIONS.values())] + [
    "OldVersions/", ".icversions/", LOCAL + "/", "*.saving"]


class TreeError(fileformat.FileFormatError):
    """A text folder that cannot be made into a document as it stands."""


# --------------------------------------------------------------- the text


def dumps(value: Any) -> str:
    """JSON laid out to be read in a diff: what is short on one line, a
    list of points a point a line, a text of many lines as its lines."""
    def put(v, depth) -> str:
        if isinstance(v, str) and "\n" in v:
            v = {"$lines": v.split("\n")}
        if not isinstance(v, (dict, list, tuple)) or not v:
            return json.dumps(v, ensure_ascii=False)
        inside = " " * (depth + 1)
        if isinstance(v, dict):
            rows = [json.dumps(str(k), ensure_ascii=False) + ": "
                    + put(x, depth + 1) for k, x in v.items()]
            a, b = "{", "}"
        else:
            rows = [put(x, depth + 1) for x in v]
            a, b = "[", "]"
        # one line when it fits
        if "$lines" not in (v if isinstance(v, dict) else ()) \
                and sum(len(r) + 2 for r in rows) + depth < WIDE \
                and not any("\n" in r for r in rows):
            return a + ", ".join(rows) + b
        return a + "\n" + ",\n".join(inside + r for r in rows) \
            + "\n" + " " * depth + b
    return put(value, 0) + "\n"


def _joined(v: Any) -> Any:
    """What dumps took apart, put back."""
    if isinstance(v, list):
        return [_joined(x) for x in v]
    if isinstance(v, dict):
        if set(v) == {"$lines"}:
            return "\n".join(v["$lines"])
        return {k: _joined(x) for k, x in v.items()}
    return v


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", str(text or "")).strip("-").lower()


def _splits(value: Any) -> bool:
    """A list worth a file for each: things with a number of their own."""
    if not isinstance(value, list) or not value:
        return False
    ids = [v.get("id") for v in value if isinstance(v, dict)]
    return (len(ids) == len(value) and len(set(ids)) == len(ids)
            and all(isinstance(i, int) and not isinstance(i, bool)
                    for i in ids))


def tree_of(manifest: Dict[str, Any], geometry: Dict[str, Any],
            extra: Dict[str, Any], binaries: Dict[str, bytes]
            ) -> Dict[str, bytes]:
    """The files of a document's folder, by their name in it, README and
    preview aside."""
    out: Dict[str, bytes] = {}
    kept = {}
    for key, value in geometry.items():
        if not _splits(value):
            kept[key] = value
            continue
        names = []
        for item in value:
            kind = _slug(item.get("type") or item.get("kind") or "")
            name = "%04d%s" % (item["id"], "-" + kind if kind else "")
            names.append(name)
            out["%s/%s.json" % (key, name)] = dumps(item).encode("utf-8")
        kept[key] = {"$each": names}
    head = {k: v for k, v in manifest.items()
            if k not in ("modified", "application")}
    out[MODEL] = dumps({"manifest": head, "geometry": kept}).encode("utf-8")
    for name, value in extra.items():
        if name not in DERIVED:
            out["extra/" + name] = dumps(value).encode("utf-8")
    for name, data in binaries.items():
        out[name] = data
    return out


def _archive_parts(path: str):
    """(manifest, geometry, extra, binaries, thumbnail) of a file, as they
    are in it."""
    manifest: Dict[str, Any] = {}
    geometry: Dict[str, Any] = {}
    extra: Dict[str, Any] = {}
    binaries: Dict[str, bytes] = {}
    thumbnail = None
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name == fileformat.BLOB_FOLDER + finished.NAME:
                continue                # made from the rest; not for git
            data = z.read(name)
            if name == fileformat.MANIFEST_NAME:
                manifest = json.loads(data.decode("utf-8"))
            elif name == fileformat.GEOMETRY_NAME:
                geometry = json.loads(data.decode("utf-8"))
            elif name == fileformat.THUMBNAIL_NAME:
                thumbnail = data
            elif name.startswith(fileformat.BLOB_FOLDER):
                binaries[name] = data
            elif name.endswith(".json"):
                extra[name] = json.loads(data.decode("utf-8"))
    return manifest, geometry, extra, binaries, thumbnail


# ------------------------------------------------------------- the folder


def folder_of(path: str) -> str:
    return path + SUFFIX


def _files(folder: str) -> List[str]:
    out = []
    for root, _dirs, names in os.walk(folder):
        for name in names:
            out.append(os.path.relpath(os.path.join(root, name), folder)
                       .replace(os.sep, "/"))
    return sorted(out)


def _read(folder: str, name: str) -> bytes:
    with open(os.path.join(folder, *name.split("/")), "rb") as f:
        return f.read()


def _same(a: bytes, b: bytes, name: str) -> bool:
    if a == b:
        return True
    # git on Windows may have given the text CRLF
    return name.endswith((".json", ".md")) and (
        a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n"))


def _value(folder: str, name: str) -> Any:
    try:
        text = _read(folder, name).decode("utf-8")
    except OSError:
        raise TreeError("%s is missing from %s" % (
            name, os.path.basename(folder))) from None
    try:
        return _joined(json.loads(text))
    except ValueError as exc:
        if re.search(r"^<{7}", text, re.M) or re.search(r"^>{7}", text, re.M):
            raise TreeError(
                "%s has a merge conflict in %s: settle it in git first"
                % (os.path.basename(folder), name)) from None
        raise TreeError("%s in %s cannot be read: %s" % (
            name, os.path.basename(folder), exc)) from None


def load(folder: str):
    """(manifest, geometry, extra, binaries, thumbnail) of a text folder."""
    head = _value(folder, MODEL)
    if not isinstance(head, dict) or "geometry" not in head:
        raise TreeError("%s holds no model" % os.path.basename(folder))
    geometry = {}
    for key, value in head["geometry"].items():
        if isinstance(value, dict) and set(value) == {"$each"}:
            items = [_value(folder, "%s/%s.json" % (key, name))
                     for name in value["$each"]]
            seen: Dict[int, str] = {}
            for name, item in zip(value["$each"], items):
                if item.get("id") in seen:
                    raise TreeError(
                        "%s: %s and %s were both made as number %s, on two "
                        "branches. Take one out of the list in %s, open the "
                        "file and make it again" % (
                            os.path.basename(folder), seen[item["id"]], name,
                            item["id"], MODEL))
                seen[item.get("id")] = name
            value = items
        geometry[key] = value
    extra, binaries, thumbnail = {}, {}, None
    for name in _files(folder):
        if name.startswith("extra/"):
            extra[name[len("extra/"):]] = _value(folder, name)
        elif name.startswith(fileformat.BLOB_FOLDER):
            binaries[name] = _read(folder, name)
        elif name == fileformat.THUMBNAIL_NAME:
            thumbnail = _read(folder, name)
    return head.get("manifest") or {}, geometry, extra, binaries, thumbnail


def explode(path: str, facts: Optional[Dict[str, str]] = None) -> List[str]:
    """The folder of a file, written or brought up to date; only what is
    different is touched.  The names of what was."""
    folder = folder_of(path)
    manifest, geometry, extra, binaries, thumbnail = _archive_parts(path)
    wanted = tree_of(manifest, geometry, extra, binaries)
    have = set(_files(folder)) if os.path.isdir(folder) else set()
    changed = []

    def put(name, data):
        if name in have and _same(_read(folder, name), data, name):
            return
        target = os.path.join(folder, *name.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
        changed.append(name)
    for name, data in wanted.items():
        put(name, data)
    # only what this writes itself is its to take away
    for name in sorted(have - set(wanted)):
        if name.endswith(".json") or name.startswith(fileformat.BLOB_FOLDER):
            os.remove(os.path.join(folder, *name.split("/")))
            changed.append(name)
            parent = os.path.dirname(os.path.join(folder, *name.split("/")))
            if parent != folder and not os.listdir(parent):
                os.rmdir(parent)
    # the picture and the page of a model that has not changed stay: a
    # picture is never the same twice, and a save is not a change
    if changed or README not in have \
            or b"<<<<<<<" in _read(folder, README):
        if thumbnail:
            put(fileformat.THUMBNAIL_NAME, thumbnail)
        put(README, readme(os.path.basename(path), manifest, geometry,
                           bool(thumbnail), facts).encode("utf-8"))
    os.utime(path)              # it says what the folder says, as of now
    return changed


def pack(folder: str, path: str = "") -> str:
    """The file of a text folder, the one it replaces kept in OldVersions."""
    path = path or folder[:-len(SUFFIX)]
    manifest, geometry, extra, binaries, thumbnail = load(folder)
    manifest.setdefault("modified", fileformat.now())
    temporary = fileformat.saving_name(path)
    try:
        with zipfile.ZipFile(temporary, "w") as z:
            def put(name, data, how=fileformat.JSON_COMPRESSION):
                z.writestr(name, data, compress_type=how)
            put(fileformat.MANIFEST_NAME, json.dumps(manifest, indent=1))
            put(fileformat.GEOMETRY_NAME, json.dumps(geometry, indent=1))
            for name, value in extra.items():
                put(name, json.dumps(value, indent=1))
            if thumbnail:
                put(fileformat.THUMBNAIL_NAME, thumbnail,
                    fileformat.BLOB_COMPRESSION)
            for name, data in binaries.items():
                put(name, data, fileformat.BLOB_COMPRESSION)
        from . import oldversions
        oldversions.stash(path, oldversions.keep_setting())
        fileformat.swap_in(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return path


def differ(path: str) -> bool:
    """Whether a file and its folder say something different."""
    folder = folder_of(path)
    manifest, geometry, extra, binaries, _t = _archive_parts(path)
    wanted = tree_of(manifest, geometry, extra, binaries)
    have = [n for n in _files(folder)
            if n not in (README, fileformat.THUMBNAIL_NAME)]
    if MODEL not in have:
        return True
    if any(n not in have or not _same(_read(folder, n), d, n)
           for n, d in wanted.items()):
        return True
    return any(n not in wanted and n.startswith((
        "extra/", fileformat.BLOB_FOLDER)) for n in have)


def freshen(path: str) -> bool:
    """Before a file is read: made again from its folder when that is the
    newer and says something else (a pull, a checkout), or when the file is
    not there at all.  True when it was."""
    folder = folder_of(path)
    if not os.path.isdir(folder) \
            or not os.path.isfile(os.path.join(folder, MODEL)):
        return False
    if os.path.isfile(path):
        stamp = os.path.getmtime(path)
        if all(os.path.getmtime(os.path.join(folder, *n.split("/")))
               <= stamp for n in _files(folder)):
            return False
        if not differ(path):
            os.utime(path)
            return False
    pack(folder, path)
    root = root_of(path)
    if root:
        _know(root, path)
    return True


# ------------------------------------------------------------ the project


def root_of(path: str) -> str:
    """The folder of the project a file is in, when that project keeps its
    documents as text for git; "" when it does not."""
    from .project import EXTENSION
    at = os.path.dirname(os.path.abspath(path))
    if any(part in SKIP for part in at.replace("\\", "/").split("/")):
        return ""
    while True:
        try:
            found = [n for n in os.listdir(at) if n.endswith(EXTENSION)]
        except OSError:
            found = []
        for name in found:
            try:
                with open(os.path.join(at, name), encoding="utf-8") as f:
                    if json.load(f).get("git"):
                        return at
            except (OSError, ValueError, AttributeError):
                continue
        if found:
            return ""           # the nearest project speaks for the file
        up = os.path.dirname(at)
        if up == at:
            return ""
        at = up


def local(root: str) -> Dict[str, Any]:
    try:
        with open(os.path.join(root, LOCAL, "local.json"),
                  encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def keep_local(root: str, **values) -> None:
    data = {**local(root), **values}
    os.makedirs(os.path.join(root, LOCAL), exist_ok=True)
    with open(os.path.join(root, LOCAL, "local.json"), "w",
              encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def _rel(root: str, path: str) -> str:
    return os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")


def _known(root: str) -> Dict[str, float]:
    """The files that have been here, and as of when each and its text
    agreed."""
    known = local(root).get("known")
    return dict(known) if isinstance(known, dict) else {}


def _know(root: str, path: str) -> None:
    keep_local(root, known={**_known(root),
                            _rel(root, path): os.path.getmtime(path)})


def forget(path: str) -> None:
    """A file that went elsewhere: one by its name that comes from git
    later is a new one, and not this one deleted here."""
    root = root_of(path)
    if root:
        keep_local(root, known={n: t for n, t in _known(root).items()
                                if n != _rel(root, path)})


def before_save(path: str) -> bool:
    """A folder newer than the file about to be replaced, somebody else's
    work pulled while it was open, is packed first, so it ends up in
    OldVersions and not nowhere.  False when the folder is in a conflict
    and must be left alone."""
    try:
        freshen(path)
        return True
    except TreeError:
        return False


def after_save(path: str, facts: Optional[Callable[[], Dict[str, str]]]
               = None) -> None:
    """The folder of a file just saved, when its project keeps one."""
    root = root_of(path)
    if not root:
        return
    told = None
    if facts is not None:
        try:
            told = facts()
        except Exception:                               # noqa: BLE001
            told = None         # a page without the mass, not a lost save
    explode(path, told)
    _know(root, path)


@dataclass
class Synced:
    made: List[str] = field(default_factory=list)       # files, from text
    written: List[str] = field(default_factory=list)    # folders, from files
    deleted_here: List[str] = field(default_factory=list)
    deleted_there: List[str] = field(default_factory=list)
    stuck: List[Tuple[str, str]] = field(default_factory=list)

    def lines(self) -> List[str]:
        out = []
        if self.made:
            out.append("Made from their text: %s" % ", ".join(self.made))
        if self.written:
            out.append("Written as text: %s" % ", ".join(self.written))
        for name in self.deleted_here:
            out.append("%s was deleted here. Delete the folder %s%s too to "
                       "delete it for everybody." % (name, name, SUFFIX))
        for name in self.deleted_there:
            out.append("%s was deleted in git. The file here is left as it "
                       "is; saving it brings it back." % name)
        for name, why in self.stuck:
            out.append(why)
        return out or ["Every file and its text agree."]


def sync(root: str) -> Synced:
    """Every document of a folder and its text brought to agree."""
    root = os.path.abspath(root)
    out = Synced()
    on = bool(root_of(os.path.join(root, "x")))
    known = _known(root)
    was = dict(known)
    here, text = [], []
    for at, dirs, names in os.walk(root):
        for d in list(dirs):
            if d.endswith(SUFFIX) and fileformat.type_for_path(
                    d[:-len(SUFFIX)]):
                text.append(os.path.join(at, d[:-len(SUFFIX)]))
                dirs.remove(d)
            elif d in SKIP:
                dirs.remove(d)
        here += [os.path.join(at, n) for n in names
                 if fileformat.type_for_path(n)]
    for path in sorted(text):
        rel = _rel(root, path)
        if not os.path.isfile(path) and rel in known:
            out.deleted_here.append(rel)
            continue
        if not os.path.isfile(os.path.join(folder_of(path), MODEL)):
            continue
        try:
            if freshen(path):
                out.made.append(rel)
            elif on and known.get(rel) != os.path.getmtime(path) \
                    and differ(path):
                explode(path)
                out.written.append(rel)
            known[rel] = os.path.getmtime(path)
        except (TreeError, OSError, ValueError, zipfile.BadZipFile) as exc:
            out.stuck.append((rel, str(exc)))
    if on:
        for path in sorted(set(here) - set(text)):
            rel = _rel(root, path)
            if rel in known:
                out.deleted_there.append(rel)
                continue
            try:
                explode(path)
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                out.stuck.append((rel, "%s: %s" % (rel, exc)))
                continue
            out.written.append(rel)
            known[rel] = os.path.getmtime(path)
        if known != was:
            keep_local(root, known=known)
    return out


def ignore_files(root: str) -> bool:
    """The lines .gitignore needs, added to what it has."""
    path = os.path.join(root, ".gitignore")
    have = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            have = f.read()
    lines = [k for k in IGNORES if k not in have.splitlines()]
    if not lines:
        return False
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(("\n" if have and not have.endswith("\n") else "")
                + "\n".join(lines) + "\n")
    return True


# --------------------------------------------------------------- the page


def _cell(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text if text is not None else "")
                  ).replace("|", "\\|").strip()


def _table(heads, rows) -> List[str]:
    return ["| %s |" % " | ".join(heads),
            "|%s" % ("---|" * len(heads))] + [
        "| %s |" % " | ".join(_cell(c) for c in r) for r in rows] + [""]


def readme(name: str, manifest: Dict[str, Any], geometry: Dict[str, Any],
           picture: bool, facts: Optional[Dict[str, str]] = None) -> str:
    """The page GitHub shows for the folder: what the document is, so a
    change to it can be read without opening it."""
    out = ["# %s" % os.path.splitext(name)[0], ""]
    if picture:
        out += ["![%s](%s)" % (name, fileformat.THUMBNAIL_NAME), ""]
    rows = [("Type", fileformat.TYPE_LABELS.get(manifest.get("type"),
                                                manifest.get("type")))]
    if geometry.get("material"):
        rows.append(("Material", geometry["material"]))
    rows.append(("Units", manifest.get("units", "mm")))
    rows += list((facts or {}).items())
    rows += [(k, v) for k, v in (geometry.get("properties") or {}).items()
             if v and isinstance(v, str)]
    out += _table(("", ""), rows)

    def items(key):
        v = geometry.get(key)
        return [x for x in v if isinstance(x, dict)] \
            if isinstance(v, list) else []
    if items("parameters"):
        out += ["## Parameters", ""] + _table(
            ("Name", "Value", "Comment"),
            [(p.get("name"), p.get("expression"), p.get("comment"))
             for p in items("parameters")])
    if items("features"):
        out += ["## Features", ""] + [
            "%d. %s%s" % (i + 1, _cell(f.get("name") or f.get("type")),
                          " (suppressed)" if f.get("suppressed") else "")
            for i, f in enumerate(items("features"))] + [""]
    if items("occurrences"):
        count: Dict[str, int] = {}
        for o in items("occurrences"):
            ref = (o.get("ref") or {}).get("path") or o.get("name") or ""
            count[ref] = count.get(ref, 0) + 1
        out += ["## Components", ""] + _table(
            ("File", "Count"), sorted(count.items()))
    if items("constraints"):
        out += ["%d constraint%s." % (
            len(items("constraints")),
            "" if len(items("constraints")) == 1 else "s"), ""]
    if items("sheets"):
        out += ["## Sheets", ""] + ["- %s" % _cell(s.get("name", "Sheet"))
                                    for s in items("sheets")] + [""]
    out.append("*Made by InventCraft from the files in this folder: change "
               "the model, not this page.*")
    return "\n".join(out) + "\n"


def main(argv: List[str]) -> int:
    """InventCraft --git-sync <folder>"""
    import sys
    if not argv or not os.path.isdir(argv[0]):
        sys.stderr.write("usage: InventCraft --git-sync <folder>\n")
        return 2
    got = sync(argv[0])
    sys.stdout.write("\n".join(got.lines()) + "\n")
    return 1 if got.stuck else 0
