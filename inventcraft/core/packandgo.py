"""Pack and Go: a file and everything it needs, in one zip.

Inventor's Pack and Go gathers an assembly or a drawing with every part it
uses into one place, so it can go to a supplier, a client or another
computer and open there as it did here. This does the same into a zip:

* every file reached from the one picked, followed all the way down: an
  assembly's components, a drawing's models, a CAM sheet's parts, and the
  files a part takes geometry from (derived and adaptive parts, a skeleton,
  imported STEP or DXF);
* optionally the drawings in the project that draw any of them, as
  Inventor's "include referencing files";
* laid out in the zip as they are on disk, under the folder they all share,
  so the relative paths the files hold still point the right way.

A reference that cannot be found is reported, not guessed at.
"""

from __future__ import annotations

import json
import os
import zipfile
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Set

from . import fileformat

# what a document may point at besides other InventCraft files
OTHER_FILES = (".step", ".stp", ".iges", ".igs", ".stl", ".dxf", ".dwg",
               ".svg", ".png", ".jpg", ".jpeg", ".pdf", ".csv", ".json")


@dataclass
class PackReport:
    root: str = ""
    files: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    outside: List[str] = field(default_factory=list)

    def summary(self) -> str:
        text = "%d file(s)" % len(self.files)
        if self.missing:
            text += ", %d missing" % len(self.missing)
        if self.outside:
            text += ", %d from another drive" % len(self.outside)
        return text


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _strings(value) -> Iterable[str]:
    """Every string anywhere in a document's data."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _looks_like_file(text: str) -> bool:
    if len(text) > 400 or "\n" in text:
        return False
    ext = os.path.splitext(text)[1].lower()
    return ext in fileformat.TYPE_BY_EXTENSION or ext in OTHER_FILES


def references(path: str) -> List[str]:
    """The files one document points at, as absolute paths, found or not:
    its listed references, and any file named in its data."""
    base = os.path.dirname(os.path.abspath(path))
    try:
        opened = fileformat.read(path)
    except Exception:
        return []
    named = [r.get("path", "") for r in opened.manifest.references or []
             if isinstance(r, dict)]
    named += [t for t in _strings(opened.geometry) if _looks_like_file(t)]
    out, seen = [], set()
    for text in named:
        if not text:
            continue
        ref = fileformat.ComponentRef(path=text,
                                      name=os.path.basename(text))
        found = ref.resolve(base)
        if found is None and "/" not in text and "\\" not in text:
            # a bare name beside a component's full path, not a file of
            # its own: only counted when it is really there
            continue
        full = found or (text if os.path.isabs(text)
                         else os.path.normpath(os.path.join(base, text)))
        key = _key(full)
        if key not in seen:
            seen.add(key)
            out.append(full)
    return out


def collect(path: str, include_drawings: bool = False,
            search_dir: Optional[str] = None) -> PackReport:
    """Everything a file needs, all the way down."""
    report = PackReport()
    start = os.path.abspath(path)
    seen: Set[str] = set()
    todo = [start]
    while todo:
        here = todo.pop(0)
        key = _key(here)
        if key in seen:
            continue
        seen.add(key)
        if not os.path.isfile(here):
            report.missing.append(here)
            continue
        report.files.append(here)
        if fileformat.type_for_path(here):
            todo += references(here)
    if include_drawings:
        folder = search_dir or os.path.dirname(start)
        packed = {_key(f) for f in report.files}
        for root, _dirs, names in os.walk(folder):
            for name in names:
                candidate = os.path.join(root, name)
                if fileformat.type_for_path(candidate) != fileformat.DRAWING:
                    continue
                if _key(candidate) in packed:
                    continue
                if any(_key(r) in packed for r in references(candidate)):
                    more = collect(candidate)
                    for extra in more.files:
                        if _key(extra) not in packed:
                            packed.add(_key(extra))
                            report.files.append(extra)
                    report.missing += [m for m in more.missing
                                       if m not in report.missing]
    report.root = _shared_root(report.files)
    return report


def _shared_root(files: List[str]) -> str:
    drives = {}
    for f in files:
        drives.setdefault(os.path.splitdrive(f)[0].lower(), []).append(f)
    if not files:
        return ""
    main = os.path.splitdrive(files[0])[0].lower()
    same = drives.get(main, files)
    try:
        return os.path.commonpath([os.path.dirname(f) for f in same])
    except ValueError:
        return os.path.dirname(files[0])


def pack(path: str, zip_path: str, include_drawings: bool = False,
         search_dir: Optional[str] = None) -> PackReport:
    """Write the zip. Files from another drive go under _other_drive/,
    where their references cannot follow; they are listed in the report."""
    report = collect(path, include_drawings, search_dir)
    root = report.root
    os.makedirs(os.path.dirname(os.path.abspath(zip_path)) or ".",
                exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for f in report.files:
            try:
                inside = os.path.relpath(f, root)
            except ValueError:
                inside = ".."
            if inside.startswith(".."):
                report.outside.append(f)
                inside = os.path.join("_other_drive", os.path.basename(f))
            archive.write(f, inside.replace(os.sep, "/"))
        archive.writestr("PACKED.json", json.dumps({
            "from": os.path.relpath(os.path.abspath(path), root)
            .replace(os.sep, "/"),
            "files": len(report.files),
            "missing": report.missing,
        }, indent=2))
    return report
