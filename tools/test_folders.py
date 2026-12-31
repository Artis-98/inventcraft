"""The folders the tests make in the temporary folder, taken away again.

A test makes folders of its own and seldom removes them: one PC had
25,000 of them, 20 GB.  The two runners, tools/run_tests.py and
tests/run.py, give each script one folder to have all of them in, and
delete that when the script ends, passed or not.  What older versions, a
script run by hand or a run that was cut off have left goes at the start
of the next run, once it is two days old.

Only folders the tests made are touched: ones named as a mkdtemp in
tests/ or tools/ names them, its prefix and eight letters after it.  A
prefix the program itself uses is left alone.  A file called
``ic-keep-old-test-folders`` in the temporary folder keeps them all.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import tempfile
import time
from typing import List, Optional, Set

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEEP = "ic-keep-old-test-folders"
DAYS = 2.0
MOST_SECONDS = 60.0             # a run is not held up longer; the next goes on

_PREFIX = re.compile(r"""mkdtemp\(\s*prefix=["'](ic[_-][\w-]+)["']""")


def _prefixes(*patterns: str) -> Set[str]:
    out: Set[str] = set()
    for pattern in patterns:
        for path in glob.glob(os.path.join(ROOT, *pattern.split("/")),
                              recursive=True):
            with open(path, encoding="utf-8", errors="replace") as fp:
                out.update(_PREFIX.findall(fp.read()))
    return out


def prefixes() -> Set[str]:
    """What the tests' own folders begin with."""
    return _prefixes("tests/*.py", "tools/*.py") \
        - _prefixes("inventcraft/**/*.py")


def _link(entry: os.DirEntry) -> bool:
    return entry.is_symlink() or entry.is_junction()


def old(folder: str, now: Optional[float] = None) -> List[str]:
    """The tests' folders in ``folder`` that are two days old."""
    names = sorted(prefixes(), key=len, reverse=True)
    if not names:
        return []
    ours = re.compile("(?:%s)[a-z0-9_]{8}" % "|".join(map(re.escape, names)))
    before = (time.time() if now is None else now) - DAYS * 86400
    out = []
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                if ours.fullmatch(entry.name) and not _link(entry) \
                        and entry.is_dir(follow_symlinks=False) \
                        and entry.stat(follow_symlinks=False).st_mtime \
                        < before:
                    out.append(entry.path)
            except OSError:
                continue
    return out


def clear_old(folder: str = "") -> int:
    """Delete them, and say how many went."""
    folder = folder or tempfile.gettempdir()
    if os.path.exists(os.path.join(folder, KEEP)):
        return 0
    until, gone = time.monotonic() + MOST_SECONDS, 0
    try:
        for path in old(folder):
            if time.monotonic() > until:
                break
            shutil.rmtree(path, ignore_errors=True)
            gone += not os.path.exists(path)
    except OSError:
        pass
    return gone


def clear(folder: str, keep: str = "") -> None:
    """A script's own folder, once it has ended; all but the file ``keep``
    in it, the log of one that failed."""
    if not keep:
        shutil.rmtree(folder, ignore_errors=True)
        return
    with os.scandir(folder) as entries:
        for entry in list(entries):
            if os.path.normcase(entry.path) == os.path.normcase(keep):
                continue
            if entry.is_dir(follow_symlinks=False) and not _link(entry):
                shutil.rmtree(entry.path, ignore_errors=True)
            else:
                try:
                    os.remove(entry.path)
                except OSError:
                    pass
