"""Bodies kept on disk, so opening an assembly does not rebuild the world.

A part file holds a feature tree and nothing else, which is the right
thing to store: it is what the user authored, it is small, and it is the
only version of the part that can be edited. The cost of that choice is
paid every time an assembly opens, because every component has to be
built again from its tree before it can be placed. On the excavator, 26
parts, that is five and a half seconds of watching a progress-free window.

Building a part and reading its finished body back are not remotely the
same price. Measured across six of the heavier parts in that assembly:

    rebuild from the tree   1.55 s
    read the body back      0.07 s       21x

So the bodies are kept. Not in the part file, which would make a document
carry a copy of itself and go stale the moment anybody edited it
elsewhere, but beside the user's own settings, keyed on the exact bytes
of the file they came from. Change the part by so much as a millimetre
and the key changes with it, so a stale body cannot be read back by
construction rather than by being careful.

What is deliberately not cached: assemblies, whose shape depends on files
other than themselves, and any part that imports external geometry, for
the same reason. A key that does not cover everything the answer depends
on is worse than no key at all.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from typing import List, Optional

from OCP.BinTools import BinTools
from OCP.TopoDS import TopoDS_Shape

from . import prefs

# Bumped when anything that changes the shape of a build changes: a new
# kernel, or a fix that makes a feature build differently. Old entries
# then simply stop matching and get pruned in time.  2: bodies are kept
# with the triangles they are drawn with, so a cached part is not only
# not rebuilt but not meshed either.  3: repairs no longer edit shared
# faces in place, and imported files are kept here too, by their bytes.
# 4: the roles of a body's faces (which feature made each) are kept
# beside it, as an index map.  5: meeting curves make profiles, and
# splines that left their plane are put back on it.
CACHE_VERSION = 8

FOLDER = "bodies"
# how much disk this may use before the oldest of it goes
BUDGET = 512 * 1024 * 1024

ENABLED = not os.environ.get("INVENTCRAFT_NO_BODY_CACHE")


def folder() -> str:
    return prefs.config_path(FOLDER)


def key_for(path: str) -> str:
    """A name for this exact file, as it is on disk right now.

    The whole file is hashed rather than its modification time. A part
    copied from somewhere else, or restored from a backup, keeps whatever
    timestamp it arrived with, and two files that are byte for byte the
    same build to the same body whatever their timestamps say.

    Within one session a file is hashed once for as long as its size and
    time stay as they were: opening an assembly asked for the same sixty
    five files six times each, and on Windows every look at a file just
    written waits for the virus scanner, a second in all.
    """
    try:
        stat = os.stat(path)
        stamp = (os.path.abspath(path), stat.st_size, stat.st_mtime_ns)
    except OSError:
        stamp = None
    known = _HASHED.get(stamp) if stamp else None
    if known is not None:
        return known
    digest = hashlib.sha256()
    digest.update(b"inventcraft-body-%d\n" % CACHE_VERSION)
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    key = digest.hexdigest()
    if stamp:
        _HASHED[stamp] = key
        while len(_HASHED) > 4096:
            _HASHED.pop(next(iter(_HASHED)))
    return key


# a file as it stands (path, size, time) -> its key; see key_for
_HASHED: dict = {}


def key_for_part(path: str) -> str:
    """A name for a part as built: its own bytes and every file it imports.

    A part that imports geometry builds to whatever that file holds, so
    the file is part of the answer and goes into the key. Change either
    and the key changes. A part whose imported file is missing gets no
    key at all, because it has no build worth keeping; nor does one that
    cannot be asked just now what it reads, as its body would be kept
    without that and come back when that has changed.
    """
    from . import fileformat

    digest = hashlib.sha256()
    digest.update(key_for(path).encode("ascii"))
    from . import paramlink
    for place in imported_files(path) + paramlink.chain(path, sure=True):
        digest.update(b"\nimport ")
        digest.update(key_for(place).encode("ascii"))
    return digest.hexdigest()


def imported_files(path: str) -> List[str]:
    """The files a part's import features read, as absolute paths."""
    from . import fileformat

    folder_of = os.path.dirname(os.path.abspath(path))
    out = []
    for place in fileformat.glance(path)["imports"]:
        if not os.path.isabs(place):
            place = os.path.normpath(os.path.join(folder_of, place))
        out.append(place)
    return out


def has(key: str) -> bool:
    """Whether a body is kept under that key."""
    return ENABLED and bool(key) and os.path.exists(_file_for(key))


def _file_for(key: str) -> str:
    return os.path.join(folder(), key[:2], key[2:] + ".bin")


def load(key: str) -> Optional[TopoDS_Shape]:
    """The body for that key, or None if it is not here or not readable."""
    if not ENABLED:
        return None
    target = _file_for(key)
    if not os.path.exists(target):
        return None
    shape = TopoDS_Shape()
    try:
        BinTools.Read_s(shape, target)
    except Exception:
        # a truncated or unreadable entry is not worth a word to anybody:
        # drop it and let the caller build
        try:
            os.remove(target)
        except OSError:
            pass
        return None
    if shape.IsNull():
        return None
    try:
        os.utime(target, None)          # it was useful, so it is recent
    except OSError:
        pass
    _read_roles(target, shape)
    _read_sizes(target, shape)
    return shape


def _sizes_file(target: str) -> str:
    return target[:-4] + ".sizes"


def _read_sizes(target: str, shape: TopoDS_Shape) -> None:
    """What the body was measured to be before, and from here on a line
    more for whatever is measured of it: weighing a log with bark on it
    takes seconds, and every parts list asked again."""
    from . import kernel
    side = _sizes_file(target)
    try:
        with open(side, encoding="utf-8") as handle:
            for line in handle:
                try:
                    kernel.sizes_given(shape, [json.loads(line)])
                except (ValueError, TypeError, IndexError):
                    continue            # a line cut short
    except OSError:
        pass

    def told(piece, what, answer) -> None:
        try:
            with open(side, "a", encoding="utf-8") as handle:
                handle.write(json.dumps([piece, what, answer]) + "\n")
        except OSError:
            pass
    kernel.tell_sizes(shape, told)


def _roles_file(target: str) -> str:
    return target[:-4] + ".prov.json" if target.endswith(".bin") \
        else target + ".prov.json"


def _read_roles(target: str, shape: TopoDS_Shape) -> None:
    """The roles kept beside a body, made known to the registry so a
    reference on the cached shape finds them. 4: written beside the body
    as an index map; a body without one simply has no roles."""
    side = _roles_file(target)
    if not os.path.exists(side):
        return
    try:
        from . import provenance
        with open(side, "r", encoding="utf-8") as handle:
            provenance.restore(shape, json.load(handle))
    except Exception:
        pass


def store(key: str, shape: Optional[TopoDS_Shape]) -> bool:
    """Keep a body under that key.  Failure here is never worth raising."""
    if not ENABLED or shape is None or shape.IsNull():
        return False
    target = _file_for(key)
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        # written beside and moved into place, so a half written file is
        # never found by anybody
        scratch = _scratch(target)
        BinTools.Write_s(shape, scratch)
        os.replace(scratch, target)
    except Exception:
        return False
    _write_roles(target, shape)
    try:
        from . import kernel
        known = kernel.sizes_known(shape)
        with open(_sizes_file(target), "w", encoding="utf-8") as handle:
            handle.writelines(json.dumps(one) + "\n" for one in known)
    except OSError:
        pass
    _read_sizes(target, shape)
    return True


def _scratch(target: str) -> str:
    """The file one write goes to first, its own: several copies of the
    program building the same part at the same moment wrote into one."""
    return "%s.%d-%d.part" % (target, os.getpid(), threading.get_ident())


def _write_roles(target: str, shape: TopoDS_Shape) -> None:
    """The roles of the body's faces, beside it: an index map and a
    fingerprint per face, never a shape (a shape is read back as new
    objects, an index into its faces is still right)."""
    side = _roles_file(target)
    try:
        from . import provenance
        data = provenance.dump(shape)
        if not data:
            if os.path.exists(side):
                os.remove(side)
            return
        scratch = _scratch(side)
        with open(scratch, "w", encoding="utf-8") as handle:
            json.dump(data, handle, separators=(",", ":"))
        os.replace(scratch, side)
    except Exception:
        pass


def cacheable(document) -> bool:
    """Whether this document's body can be kept under its part's key.

    It can now even when it imports geometry, because key_for_part hashes
    the imported files too. Kept as the one place that decides, for the
    day something else a part depends on turns up.
    """
    return True


def size() -> int:
    total = 0
    for base, _dirs, files in os.walk(folder()):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    return total


def prune(budget: int = BUDGET) -> int:
    """Drop the least recently used until it fits.  Returns bytes freed."""
    entries = []
    for base, _dirs, files in os.walk(folder()):
        for name in files:
            full = os.path.join(base, name)
            try:
                stat = os.stat(full)
            except OSError:
                continue
            entries.append((stat.st_atime, stat.st_size, full))
    total = sum(e[1] for e in entries)
    if total <= budget:
        return 0
    freed = 0
    for _when, bytes_, full in sorted(entries):
        if total - freed <= budget:
            break
        try:
            os.remove(full)
            freed += bytes_
            if full.endswith(".bin"):
                try:
                    os.remove(_roles_file(full))
                except OSError:
                    pass
                try:
                    os.remove(_sizes_file(full))
                except OSError:
                    pass
        except OSError:
            pass
    return freed


def clear() -> int:
    """Throw all of it away.  Nothing is lost: it all rebuilds."""
    freed = size()
    for base, _dirs, files in os.walk(folder()):
        for name in files:
            try:
                os.remove(os.path.join(base, name))
            except OSError:
                pass
    return freed


_last_prune = 0.0


def housekeep() -> None:
    """Keep the cache inside its budget, occasionally rather than always."""
    global _last_prune
    now = time.time()
    if now - _last_prune < 300:
        return
    _last_prune = now
    prune()
