"""What was not saved when the program went down.

While a document has changes that are not saved, its latest state is kept
in a folder of this run's own, under ``recovery`` beside the preferences.
Closing the program properly takes the folder away; one still there with
nobody holding it is what a crash, a dead battery or a forced restart left
behind, and is offered the next time the program starts.

A state is the same text an undo step is, so putting one back is opening
the saved file and taking that step: Undo then goes back to the file.
"""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import prefs

FOLDER = "recovery"
LOCK = "running"


def home() -> str:
    return os.path.join(prefs.config_dir(), FOLDER)


def _hold(path: str) -> Optional[Any]:
    """The file opened and locked to this process, or None when another
    has it. The system lets go of it however the process ends, which a
    process number written in a file does not tell."""
    handle = None
    try:
        handle = open(path, "a+b")
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError:
        if handle is not None:
            handle.close()
        return None


def _write(path: str, data: bytes) -> None:
    """Beside it, then swapped in: going down in the middle of a write
    leaves the one before."""
    with open(path + ".part", "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(path + ".part", path)


class Keeper:
    """This run's folder of unsaved states."""

    def __init__(self) -> None:
        self.folder = ""
        self._lock: Any = None
        self._kept: Dict[str, int] = {}

    def _open(self) -> None:
        if self._lock is not None:
            return
        self.folder = os.path.join(home(), "%s-%s" % (
            time.strftime("%Y%m%d-%H%M%S"), uuid.uuid4().hex[:6]))
        os.makedirs(self.folder, exist_ok=True)
        self._lock = _hold(os.path.join(self.folder, LOCK))

    def keep(self, key: str, state: str, title: str, path: str, kind: str,
             pictures: Optional[Dict[str, bytes]] = None) -> bool:
        """Keep a document's state, when it is not the one kept already."""
        mark = hash(state)
        if self._kept.get(key) == mark:
            return False
        self._open()
        names = []
        for name, data in (pictures or {}).items():
            # a picture is named after what is in it, so once is enough
            where = os.path.join(self.folder, name)
            if not os.path.exists(where):
                _write(where, data)
            names.append(name)
        _write(os.path.join(self.folder, key + ".json"), json.dumps({
            "title": title, "path": path, "type": kind, "at": time.time(),
            "pictures": names, "state": state}).encode("utf-8"))
        self._kept[key] = mark
        return True

    def drop(self, key: str) -> None:
        """Saved or closed: nothing to bring back."""
        if self._kept.pop(key, None) is None:
            return
        try:
            os.remove(os.path.join(self.folder, key + ".json"))
        except OSError:
            pass

    @property
    def keys(self) -> List[str]:
        return list(self._kept)

    def finish(self) -> None:
        """Closed the way it should be."""
        if self._lock is not None:
            self._lock.close()
            self._lock = None
            shutil.rmtree(self.folder, ignore_errors=True)
        self._kept.clear()


@dataclass
class Left:
    """One document a run that went down had not saved."""

    file: str
    title: str
    path: str
    type: str
    at: float
    tried: int = 0
    pictures: List[str] = field(default_factory=list)

    @property
    def saved_since(self) -> bool:
        """Whether the file itself is newer than this."""
        try:
            return bool(self.path) and os.path.getmtime(self.path) > self.at
        except OSError:
            return False

    def state(self) -> str:
        with open(self.file, encoding="utf-8") as handle:
            return str(json.load(handle)["state"])

    def picture_data(self) -> Dict[str, bytes]:
        out = {}
        for name in self.pictures:
            try:
                with open(os.path.join(os.path.dirname(self.file),
                                       os.path.basename(name)), "rb") as fp:
                    out[os.path.splitext(name)[0]] = fp.read()
            except OSError:
                pass
        return out

    def trying(self) -> None:
        """Written down before it is opened: one that takes the program
        down again says so the next time."""
        with open(self.file, encoding="utf-8") as handle:
            data = json.load(handle)
        self.tried = data["tried"] = int(data.get("tried", 0)) + 1
        _write(self.file, json.dumps(data).encode("utf-8"))

    def forget(self) -> None:
        """Brought back, or not wanted; the folder goes with its last."""
        folder = os.path.dirname(self.file)
        try:
            os.remove(self.file)
        except OSError:
            return
        if not any(n.endswith(".json") for n in os.listdir(folder)):
            shutil.rmtree(folder, ignore_errors=True)


def others_running() -> bool:
    """Whether another run holds unsaved work, or one is still ending."""
    try:
        folders = [e.path for e in os.scandir(home()) if e.is_dir()]
    except OSError:
        return False
    for folder in folders:
        lock = _hold(os.path.join(folder, LOCK))
        if lock is None:
            return True
        lock.close()
    return False


def left_behind() -> List[Left]:
    """What runs that are no longer there had not saved, newest first."""
    out: List[Left] = []
    try:
        folders = [e.path for e in os.scandir(home()) if e.is_dir()]
    except OSError:
        return out
    for folder in folders:
        lock = _hold(os.path.join(folder, LOCK))
        if lock is None:
            continue                    # another window, still open
        lock.close()
        found = []
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".json"):
                continue
            where = os.path.join(folder, name)
            try:
                with open(where, encoding="utf-8") as handle:
                    data = json.load(handle)
                found.append(Left(
                    file=where, title=str(data["title"]),
                    path=str(data["path"]), type=str(data["type"]),
                    at=float(data["at"]), tried=int(data.get("tried", 0)),
                    pictures=[str(p) for p in data.get("pictures", [])]))
                json.loads(data["state"])
            except (OSError, ValueError, KeyError, TypeError):
                # not readable: nothing in it to bring back
                found = [f for f in found if f.file != where]
        if not found and time.time() - os.path.getmtime(folder) > 3600:
            # not one another window is making this moment
            shutil.rmtree(folder, ignore_errors=True)
        out += found
    return sorted(out, key=lambda f: -f.at)
