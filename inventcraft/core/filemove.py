"""A file renamed or moved, and every file that uses it told.

SolidWorks renames a part from the assembly's tree and mends what points at
it.  Done in Explorer the same rename breaks every assembly, drawing and
mould that uses the part, and each has to be opened and shown the file.

What a file points at is written in it as text: a component's path, a
drawing's model, the part another was derived from, a STEP file.  So the
files of the project are read, each path that leads to the old place is
written anew, and so are the names taken from the file: ``Bolt:2`` in the
tree becomes ``Screw:2``, and a name somebody gave stays.  A file that moves
to another folder has its own paths written from there.

Nothing is half done: every new file is made first, then all are put in
place, and if one will not go the others are put back.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence

from . import fileformat, gittree, oldversions
from .packandgo import _looks_like_file

SKIP = {n.lower() for n in gittree.SKIP + ("node_modules", "AppData")}
# keys that hold what a file is called, not where it is
NAMES = ("name", "label", "source_name")
BAD = '<>:"/\\|?*'
RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)$", re.I)


ALREADY = "It is there already."


class MoveError(Exception):
    """It cannot be done, in words for the window; nothing was changed."""


class Stopped(Exception):
    """The search was called off.  Who uses the file is not known then, so
    it cannot be moved either."""


@dataclass
class Moved:
    old: str = ""
    new: str = ""
    # the files that use it, written again
    users: List[str] = field(default_factory=list)


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


# ------------------------------------------------------------- who uses it

def files_in(folder: str, depth: Optional[int] = None,
             tell: Any = None) -> Iterable[str]:
    """Every InventCraft document under a folder, old versions aside.
    ``tell`` hears of each folder as it is come to."""
    top = os.path.abspath(folder)
    for root, dirs, names in os.walk(top):
        if tell is not None:
            tell(root)
        deep = os.path.relpath(root, top).count(os.sep) + (root != top)
        dirs[:] = [] if depth is not None and deep >= depth else [
            d for d in dirs if d.lower() not in SKIP
            and not d.startswith(".") and not d.endswith(gittree.SUFFIX)]
        for name in names:
            if fileformat.type_for_path(name):
                yield os.path.join(root, name)


def _everybodys(folder: str) -> bool:
    """A drive, or the user's own folder or one of the usual ones in it:
    not a job's, and too big to go to the bottom of."""
    home = _key(os.path.expanduser("~"))
    key = _key(folder)
    up = os.path.dirname(key)
    if os.path.basename(up).startswith("onedrive"):
        up = os.path.dirname(up)        # Documents, kept in the cloud
    return key in (up, home, _key(tempfile.gettempdir())) or up == home \
        or home.startswith(key.rstrip(os.sep) + os.sep)


def where_to_look(path: str, folders: Sequence[str]) -> List[tuple]:
    """(folder, how deep) for each to go through, none twice: these, the
    file's own, and the one that is in, where a job keeps its parts and its
    assemblies side by side.  All the way down, but for a folder that is no
    job's."""
    own = os.path.dirname(os.path.abspath(path))
    near = os.path.dirname(own)
    wanted = [os.path.abspath(f) for f in folders
              if f and os.path.isdir(f)]
    limited = []
    if not any(_inside(path, f) for f in wanted):
        for each in (own, near):
            (limited if _everybodys(each) else wanted).append(each)
    whole: List[str] = []
    for each in sorted(wanted, key=lambda f: len(_key(f))):
        if not any(_key(each) == _key(w) or _inside(each, w)
                   for w in whole):
            whole.append(each)
    # of two that are no job's, the one that has the other in it is not
    # gone through for it: a drive for the sake of a file in Documents
    return [(f, None) for f in whole] + [
        (f, 3) for f in limited[:1]
        if not any(_key(f) == _key(w) or _inside(f, w) for w in whole)]


def users_of(path: str, folders: Sequence[str],
             others: Sequence[str] = (), tell: Any = None) -> List[str]:
    """The files that point at ``path``: in these folders and round its
    own, all the way down, and among ``others``."""
    return users_of_each([path], folders, others, tell)[0]


def users_of_each(paths: Sequence[str], folders: Sequence[str],
                  others: Sequence[str] = (), tell: Any = None,
                  unread: Optional[List[str]] = None) -> List[List[str]]:
    """``users_of`` for several files that stand in one folder, each file
    read once.  ``tell(folder)`` is called all along, and may raise
    ``Stopped``.  ``unread`` takes those that could not be looked into, held
    by another program or broken: whether they use it is not known."""
    paths = [os.path.abspath(p) for p in paths]
    seen: set = set()
    out: List[List[str]] = [[] for _ in paths]

    def candidates():
        yield from others
        for folder, depth in where_to_look(paths[0], folders):
            yield from files_in(folder, depth, tell)

    for each in candidates():
        key = _key(each)
        if key in seen:
            continue
        seen.add(key)
        if not fileformat.type_for_path(each):
            continue
        if tell is not None:
            tell(os.path.dirname(each))
        parts = _read(each)
        if not parts and unread is not None and os.path.isfile(each) \
                and key not in map(_key, paths):
            unread.append(os.path.abspath(each))
        for path, found in zip(paths, out):
            if parts and key != _key(path) and _uses(each, path, parts):
                found.append(os.path.abspath(each))
    return [sorted(found, key=str.lower) for found in out]


def mentions(snapshot: str, at: str, path: str) -> bool:
    """Whether an open document, as it is now, points at ``path``."""
    if json.dumps(os.path.basename(path))[1:-1].lower() \
            not in snapshot.lower() \
            and os.path.basename(path).lower() not in snapshot.lower():
        return False
    pointer = _Pointer(at or path, at or path, path, path)
    pointer.walk(json.loads(snapshot))
    return pointer.hits > 0


def _inside(path: str, folder: str) -> bool:
    return _key(path).startswith(_key(folder).rstrip(os.sep) + os.sep)


def _read(user: str) -> Dict[str, str]:
    try:
        gittree.freshen(user)
        return _texts(user)
    except Exception:                                   # noqa: BLE001
        return {}


def _uses(user: str, path: str, parts: Dict[str, str]) -> bool:
    # most files say no here, without being taken apart
    name = json.dumps(os.path.basename(path))[1:-1].lower()
    if not any(name in raw.lower() for raw in parts.values()):
        return False
    pointer = _Pointer(user, user, path, path)
    for raw in parts.values():
        pointer.walk(json.loads(raw))
    return pointer.hits > 0


def _texts(path: str) -> Dict[str, str]:
    """The JSON members of an archive, by name."""
    with fileformat._open(path) as archive:
        return {name: archive.read(name).decode("utf-8")
                for name in archive.namelist() if name.endswith(".json")}


# ------------------------------------------------------------- the paths

class _Pointer:
    """Writes one document's data again, with ``old`` where ``new`` is.

    ``was`` and ``now`` are where the document itself is before and after:
    the same, but for the one that moves.
    """

    def __init__(self, was: str, now: str, old: str, new: str) -> None:
        self.was = os.path.dirname(os.path.abspath(was))
        self.now = os.path.dirname(os.path.abspath(now))
        self.old, self.new = os.path.abspath(old), os.path.abspath(new)
        self.hits = 0
        self.renamed: Dict[str, str] = {}

    def path(self, text: str, small: bool = False) -> Optional[str]:
        """A path as it has to read now, or None when it is not one that
        changes."""
        if not _looks_like_file(text):
            return None
        whole = os.path.isabs(text)
        full = os.path.normpath(text if whole
                                else os.path.join(self.was, text))
        if _key(full) != _key(self.old) and not os.path.exists(full):
            # a folder that moved since: found as opening it would
            full = fileformat.rebase_path(text, self.was) or full
        if _key(full) == _key(self.old):
            self.hits += 1
            full = self.new
        elif whole or self.was == self.now or not os.path.exists(full):
            return None
        out = os.path.abspath(full) if whole else fileformat.relative_path(
            full, self.now)
        # what a parts list goes by is in small letters
        return out.lower() if small and text == text.lower() else out

    def named(self, text: str) -> str:
        """A name taken from the file's, taken from the new one."""
        old, new = _stem(self.old), _stem(self.new)
        if text == os.path.basename(self.old):
            return os.path.basename(self.new)
        if text == old:
            return new
        m = re.fullmatch(re.escape(old) + r"(:\d+)", text)
        return new + m.group(1) if m else text

    def walk(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.path(value) or value
        if isinstance(value, list):
            out = [self.walk(v) for v in value]
            self._unique(value, out)
            return out
        if not isinstance(value, dict):
            return value
        before, mine, out = self.hits, 0, {}
        for key, v in value.items():
            if key in NAMES and isinstance(v, str):
                out[key] = v
                continue
            at = self.hits
            out[self.path(key, True) or key] = (
                self.path(v, True) or v if key == "key"
                and isinstance(v, str) else self.walk(v))
            if isinstance(v, str) or key == "ref":
                mine += self.hits - at
        if mine and self.hits > before:
            for key in NAMES:
                if isinstance(out.get(key), str):
                    out[key] = self.named(out[key])
        return out

    def _unique(self, before: List[Any], after: List[Any]) -> None:
        """Components' new names, kept apart from the ones there are."""
        rows = [(b, a) for b, a in zip(before, after)
                if isinstance(a, dict) and "ref" in a
                and isinstance(a.get("name"), str)]
        taken = {a["name"] for b, a in rows if a["name"] == b.get("name")}
        for b, a in rows:
            if a["name"] == b.get("name"):
                continue
            stem, number = a["name"], 0
            if ":" in stem:
                stem, tail = stem.rsplit(":", 1)
                number = int(tail) if tail.isdigit() else 0
            while a["name"] in taken:
                number += 1
                a["name"] = "%s:%d" % (stem, number)
            taken.add(a["name"])
            self.renamed[b["name"]] = a["name"]

    def quoted(self, value: Any) -> Any:
        """A rule speaks of a component by its name, between quotes."""
        if isinstance(value, list):
            return [self.quoted(v) for v in value]
        if isinstance(value, dict):
            return {k: self.quoted(v) for k, v in value.items()}
        if isinstance(value, str) and any(
                q + n + q in value for n in self.renamed for q in "\"'"):
            return re.sub(
                r"([\"'])(%s)\1" % "|".join(map(re.escape, sorted(
                    self.renamed, key=len, reverse=True))),
                lambda m: m[1] + self.renamed[m[2]] + m[1], value)
        return value


def _written(source: str, target: str, pointer: _Pointer) -> bool:
    """``source`` with its paths written again, as ``target``; False, and
    nothing written, when none changes."""
    texts, changed = _texts(source), {}
    for name, raw in texts.items():
        data = json.loads(raw)
        fresh = pointer.walk(data)
        if fresh != data:
            changed[name] = fresh
    if pointer.renamed:
        for name, raw in texts.items():
            data = changed.get(name) or json.loads(raw)
            fresh = pointer.quoted(data)
            if fresh != data:
                changed[name] = fresh
    if not changed:
        return False
    with fileformat._open(source) as was, \
            zipfile.ZipFile(target, "w") as now:
        for info in was.infolist():
            if info.filename in changed:
                now.writestr(info.filename, json.dumps(
                    changed[info.filename], indent=1),
                    compress_type=fileformat.JSON_COMPRESSION,
                    compresslevel=fileformat.JSON_COMPRESS_LEVEL)
            else:
                now.writestr(info, was.read(info.filename))
    return True


# ------------------------------------------------------------- the move

def target_for(old: str, name: str, folder: str = "") -> str:
    """Where a file goes, from what was typed: its kind's ending is kept,
    typed or not."""
    ext = os.path.splitext(old)[1]
    name = name.strip()
    if name.lower().endswith(ext.lower()):
        name = name[:-len(ext)]
    return os.path.join(folder.strip() or os.path.dirname(
        os.path.abspath(old)), name.rstrip(" .") + ext)


def problem(old: str, name: str, folder: str = "") -> str:
    """Why it cannot go there, or ""."""
    if not os.path.isfile(old):
        return "The file is not there."
    new = target_for(old, name, folder)
    stem = os.path.basename(new)[:-len(os.path.splitext(old)[1])]
    if not stem.strip():
        return "Give it a name."
    if any(c in BAD or ord(c) < 32 for c in name) or RESERVED.match(stem):
        return "A file name cannot have any of these: < > : \" / \\ | ? *"
    if not os.path.isdir(os.path.dirname(new)):
        return "That folder is not there."
    if os.path.abspath(new) == os.path.abspath(old):
        return ALREADY
    if os.path.exists(new) and _key(new) != _key(old):
        return "There is a %s there already." % os.path.basename(new)
    return ""


def _copy_new(source: str, target: str) -> None:
    """A copy where there is no file: one that is there is never touched."""
    with open(source, "rb") as was, open(target, "xb") as now:
        try:
            shutil.copyfileobj(was, now)
        except BaseException:
            now.close()
            os.remove(target)
            raise
    shutil.copystat(source, target)


def _put(old: str, new: str) -> None:
    """The file moved, never onto another.  ``problem`` looked, but one can
    have come since: from a sync, or somebody else on a shared folder."""
    try:
        if os.name == "nt" or _key(old) == _key(new):
            os.rename(old, new)         # Windows refuses a name in use
            return
        # elsewhere a rename takes the place of what is there; a link
        # does not
        os.link(old, new)
    except FileExistsError:
        raise MoveError("There is a %s there already."
                        % os.path.basename(new)) from None
    except OSError:                     # another drive, or no links there
        try:
            _copy_new(old, new)
        except FileExistsError:
            raise MoveError("There is a %s there already."
                            % os.path.basename(new)) from None
    try:
        os.remove(old)
    except OSError:
        os.remove(new)
        raise


def _undo(old: str, new: str, gone: bool, done: Sequence[tuple],
          own: str) -> List[str]:
    """All of it put back, and what would not go: one that is held by
    somebody just then does not keep the others from it."""
    stuck = []
    for where, copy in done:
        if copy:
            try:
                shutil.copy2(copy, where)
            except OSError:
                stuck.append(where)
    try:
        if gone and _key(new) == _key(old):
            os.rename(new, old)         # its capitals as they were
        elif gone:
            _copy_new(own, old)
            os.remove(new)
    except OSError:
        stuck.append(new)
    return stuck


def move(old: str, new: str, users: Sequence[str]) -> Moved:
    """The file put at ``new``, and ``users`` pointed there."""
    old, new = os.path.abspath(old), os.path.abspath(new)
    why = problem(old, os.path.basename(new), os.path.dirname(new))
    if why:
        raise MoveError(why)
    users = [os.path.abspath(u) for u in users if _key(u) != _key(old)]
    for each in [old] + users:
        if not os.access(each, os.W_OK):
            raise MoveError("%s is read only."
                            % os.path.basename(each))
    keep = tempfile.mkdtemp(prefix="ic_move_")
    ready: List[tuple] = []             # (made, where it goes, kept copy)
    done: List[tuple] = []
    gone = False
    stuck: List[str] = []
    # its own text too, while the two can still be told apart by date
    mirrors = {u: gittree.before_save(u) for u in [old] + list(users)}
    agrees = mirrors.pop(old)
    try:
        for n, user in enumerate(users):
            made = fileformat.saving_name(user)
            ready.append((made, user, os.path.join(
                keep, "%d %s" % (n + 1, os.path.basename(user)))))
            if not _written(user, made, _Pointer(user, user, old, new)):
                ready.pop()
                continue
            shutil.copy2(user, ready[-1][2])
        own = fileformat.saving_name(new)
        ready.append((own, new, ""))
        if _key(os.path.dirname(old)) == _key(os.path.dirname(new)) \
                or not _written(old, own, _Pointer(old, new, old, new)):
            ready.pop()
            own = ""
        shutil.copy2(old, os.path.join(keep, "own"))
        _put(old, new)
        gone = True
        for made, where, copy in ready:
            fileformat.swap_in(made, where)
            done.append((where, copy))
    except Exception as exc:
        stuck = _undo(old, new, gone, done, os.path.join(keep, "own"))
        if stuck:
            raise MoveError(
                "Not all of it could be put back: %s. The files as they were "
                "are in %s" % (", ".join(map(os.path.basename, stuck)),
                               keep)) from exc
        raise MoveError("Nothing was changed: %s" % exc) from exc
    finally:
        for made, _where, _copy in ready:
            if os.path.exists(made):
                os.remove(made)
        if not stuck:
            shutil.rmtree(keep, ignore_errors=True)
    _follow(old, new, agrees)
    for user, kept in mirrors.items():
        if kept:
            gittree.after_save(user)
    return Moved(old, new, [w for w, copy in done if copy])


def _follow(old: str, new: str, agrees: bool = True) -> None:
    """What stands beside a file goes with it: its old versions, and its
    text for git.  Neither is worth undoing the move for."""
    try:
        for number, path in oldversions.versions(old):
            where = oldversions.folder_for(new)
            os.makedirs(where, exist_ok=True)
            target = os.path.join(where, "%s.%04d%s" % (
                _stem(new), number, os.path.splitext(new)[1]))
            if not os.path.exists(target) or _key(target) == _key(path):
                shutil.move(path, target)
    except OSError:
        pass
    try:
        text = gittree.folder_of(old)
        if os.path.isdir(text):
            shutil.move(text, gittree.folder_of(new))
            if agrees:
                gittree.after_save(new)
            gittree.forget(old)
    except (OSError, gittree.TreeError):
        pass
