"""Files dropped on an assembly: what is in them, and where they are kept.

A STEP file from a supplier's page lies among the downloads, or in a ZIP
there. The part made from it goes on reading it, so it is copied beside
the assembly first: tidying the downloads away must not empty a part.

A ZIP comes from anywhere, so it is not believed. Only CAD files are taken
out of it, by names made safe here and never by a path that leads out of
the folder, and no more of it than ``MOST_BYTES``, counted as it is
unpacked and not as the ZIP says.
"""
from __future__ import annotations

import filecmp
import os
import re
import shutil
import stat
import zipfile
import zlib
from typing import Dict, List, Sequence, Tuple

from .standard_parts import FOREIGN, NATIVE, PLACEABLE

ZIP = ".zip"
MOST_FILES = 500                # CAD files taken out of one ZIP
MOST_BYTES = 1 << 30            # and how much they may come to, unpacked
MOST_ENTRIES = 20000            # a ZIP with more in it is not looked through
MOST_PLACED = 20                # more than this are not put in all at once

_DEVICES = {"con", "prn", "aux", "nul"} | {
    "%s%d" % (name, n) for name in ("com", "lpt") for n in range(1, 10)}


class DropError(Exception):
    """Why a dropped file is not taken, in words for the person."""


def taken(path: str) -> bool:
    """Whether a file dragged over an assembly is one it takes."""
    return os.path.splitext(path)[1].lower() in PLACEABLE + (ZIP,)


def _safe(name: str) -> List[str]:
    """A ZIP's name for a file as folders and a file name that stay where
    they are put, or [] for one that would not."""
    parts = [p for p in name.replace("\\", "/").split("/") if p != "."]
    if not parts or name.startswith(("/", "\\")) or len(parts) > 12:
        return []
    out = []
    for part in parts:
        clean = part.rstrip(". ")
        if not clean or part == ".." or re.search(r'[<>:"|?*\x00-\x1f]', part) \
                or clean.split(".")[0].strip().lower() in _DEVICES \
                or len(part) > 150:
            return []
        out.append(clean)
    return out


def _cad_files(archive: zipfile.ZipFile
               ) -> List[Tuple[zipfile.ZipInfo, List[str]]]:
    entries = archive.infolist()
    if len(entries) > MOST_ENTRIES:
        raise DropError("There are too many files in it.")
    out, seen = [], {}
    for info in entries:
        if info.is_dir() or not info.filename.lower().endswith(PLACEABLE):
            continue
        if stat.S_ISLNK(info.external_attr >> 16):
            continue
        parts = _safe(info.filename)
        key = "/".join(parts).lower()
        if not parts or parts[0] == "__MACOSX":
            continue
        if key in seen:
            raise DropError("Two files would have the same name: %s and %s. "
                            "Rename one before placing them."
                            % (seen[key], info.filename))
        seen[key] = info.filename
        if info.flag_bits & 1:
            raise DropError("It is locked with a password. Unpack it first.")
        out.append((info, parts))
    if not out:
        raise DropError("There is no part, assembly, STEP or IGES file in "
                        "it.")
    if len(out) > MOST_FILES or sum(i.file_size for i, _p in out) \
            > MOST_BYTES:
        raise DropError("It is too big to place from. Unpack it and drop "
                        "the files you need.")
    return out


def _holds(folder: str, files) -> bool:
    """Whether a folder is this very ZIP, unpacked before."""
    for info, parts in files:
        path = os.path.join(folder, *parts)
        try:
            if os.path.getsize(path) != info.file_size:
                return False
            crc = 0
            with open(path, "rb") as fp:
                while True:
                    block = fp.read(1 << 20)
                    if not block:
                        break
                    crc = zlib.crc32(block, crc)
            if crc != info.CRC:
                return False
        except OSError:
            return False
    return True


def unpack(path: str, folder: str) -> List[str]:
    """The CAD files of a ZIP, unpacked into a folder of its own inside
    ``folder``; the same ZIP again finds the ones already there."""
    try:
        with zipfile.ZipFile(path) as archive:
            files = _cad_files(archive)
            stem = (_safe(os.path.splitext(os.path.basename(path))[0])
                    or ["Unpacked"])[-1]
            os.makedirs(folder, exist_ok=True)
            for n in range(1, 1000):
                into = os.path.join(folder, stem + (
                    "" if n == 1 else " (%d)" % n))
                # Only the import that claims the folder may clean it up.
                try:
                    os.mkdir(into)
                except FileExistsError:
                    if _holds(into, files):
                        return [os.path.join(into, *p) for _i, p in files]
                    continue
                break
            else:
                raise DropError("It has been unpacked too many times.")
            left = MOST_BYTES
            try:
                for info, parts in files:
                    target = os.path.join(into, *parts)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with archive.open(info) as src, open(target, "xb") as out:
                        while True:
                            block = src.read(1 << 20)
                            if not block:
                                break
                            left -= len(block)
                            if left < 0:
                                raise DropError("It is too big to place "
                                                "from.")
                            out.write(block)
            except BaseException:
                # made here a moment ago, and only half of it
                shutil.rmtree(into, ignore_errors=True)
                raise
            return [os.path.join(into, *p) for _i, p in files]
    except DropError:
        raise
    except (OSError, ValueError, RuntimeError, EOFError, zlib.error,
            zipfile.BadZipFile, NotImplementedError) as exc:
        raise DropError("It could not be read: %s" % exc) from exc


def to_place(files: Sequence[str]) -> List[str]:
    """Which files of an unpacked ZIP to place. Our own first: those no
    other one in it uses, so an assembly comes once and not again as its
    parts. Otherwise each STEP or IGES file, one where both hold the same
    part."""
    own = [f for f in files if f.lower().endswith(NATIVE)]
    if own:
        from .packandgo import references

        def key(path: str) -> str:
            return os.path.normcase(os.path.abspath(path))
        used = {key(r) for f in own for r in references(f) if key(r) != key(f)}
        return [f for f in own if key(f) not in used] or own
    best: Dict[str, str] = {}
    for f in files:
        stem, extension = os.path.splitext(f)
        held = best.get(stem.lower())
        if held is None or FOREIGN.index(extension.lower()) \
                < FOREIGN.index(os.path.splitext(held)[1].lower()):
            best[stem.lower()] = f
    return list(best.values())


def _within(path: str, folder: str) -> bool:
    if not folder:
        return False
    a = os.path.normcase(os.path.abspath(path))
    b = os.path.normcase(os.path.abspath(folder))
    return a.startswith(b.rstrip(os.sep) + os.sep)


def keep(path: str, folder: str, homes: Sequence[str] = ()) -> str:
    """A STEP or IGES file where it will stay: as it is inside one of the
    ``homes``, the assembly's folder and the project's, copied into
    ``folder`` from anywhere else."""
    if any(_within(path, home) for home in (folder,) + tuple(homes)):
        return path
    os.makedirs(folder, exist_ok=True)
    stem, extension = os.path.splitext(os.path.basename(path))
    for n in range(1, 1000):
        target = os.path.join(folder, stem + (
            "" if n == 1 else " (%d)" % n) + extension)
        if not os.path.exists(target):
            shutil.copyfile(path, target)
            return target
        if filecmp.cmp(path, target, shallow=False):
            return target
    raise DropError("There are too many files of that name.")


__all__ = ["DropError", "MOST_PLACED", "ZIP", "keep", "taken", "to_place",
           "unpack"]
