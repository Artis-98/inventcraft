"""What the program was doing when it stopped answering, in a file.

A hang leaves nothing behind: the user ends the program, and all there is
to go on is that it happened. So while the window runs, a thread looks
every few seconds whether it still turns over, and when it has not for
``HUNG`` seconds writes down where every thread stands and what the worker
processes are at. The file is ``hang.log`` beside the preferences. It names
places in the program, no documents, and goes nowhere by itself: the user
sends it, or not.

There are three ways to be stuck, and each is noticed differently:

* the window waits for something: the thread here sees it and writes;
* the window is inside one long call into the geometry library, which
  holds Python's lock, so the thread here cannot run either: then
  faulthandler, which needs no lock, writes. It is only ever due when the
  lock was not to be had for ``LOCKED`` seconds, since this thread puts it
  off each time it runs: reading the threads' places while they move on
  could take the program down;
* the window turns over, but a click is held back: whoever holds it says
  so, with ``note``.
"""

from __future__ import annotations

import faulthandler
import os
import platform
import sys
import threading
import time
import traceback
from typing import Any, Optional

HUNG = 20.0         # seconds without turning over before it is written down
LOCKED = 60.0       # seconds without Python's lock before faulthandler does
LOOK = 4.0          # how often the thread looks
KEEP = 256 * 1024   # the file starts again beyond this


def path() -> str:
    from . import prefs
    return os.path.join(prefs.config_dir(), "hang.log")


def _memory_mb(process: Any) -> str:
    """What a worker holds, where the system tells it simply."""
    if sys.platform != "win32":
        return "?"
    try:
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD),
                        ("PageFaultCount", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in (
                    "PeakWorkingSetSize", "WorkingSetSize",
                    "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                    "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                    "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]
        handle = int(process._handle) if process is not None else -1
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        ask = ctypes.WinDLL("kernel32").K32GetProcessMemoryInfo
        ask.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        if not ask(handle, ctypes.byref(counters), counters.cb):
            return "?"
        return "%d" % (counters.PrivateUsage >> 20)
    except Exception:                                   # noqa: BLE001
        return "?"


def _workers() -> str:
    from . import workers
    held = workers._POOL
    if held is None:
        return "no workers started\n"
    return "".join(
        "worker %d: %s, %s MB, at work on: %s\n" % (
            worker.pid,
            "gone" if not worker.alive else
            "loaded" if worker.ready.is_set() else "still loading",
            _memory_mb(worker.process),
            ", ".join(worker.doing()) or "nothing")
        for worker in list(held._workers))


def _threads() -> str:
    names = {t.ident: t.name for t in threading.enumerate()}
    me = threading.get_ident()
    out = []
    frames = sys._current_frames()
    for ident in sorted(frames, key=lambda i:
                        i != threading.main_thread().ident):
        # the threads that read and write for a worker all look the same
        name = names.get(ident, "?")
        if name.startswith("inventcraft-worker") or (
                ident == me and ident != threading.main_thread().ident):
            continue
        out.append("thread %s:\n%s" % (
            name, "".join(traceback.format_stack(frames[ident]))))
    return "\n".join(out)


def _put(text: str) -> None:
    try:
        where = path()
        os.makedirs(os.path.dirname(where), exist_ok=True)
        fresh = os.path.exists(where) and os.path.getsize(where) > KEEP
        with open(where, "w" if fresh else "a", encoding="utf-8") as handle:
            handle.write(text)
    except OSError:
        pass                        # a full disk, a folder that is locked


def note(what: str) -> None:
    """Write down that the program does not answer, and where it stands."""
    from .. import __version__
    try:
        _put("\n==== %s  InventCraft %s, %s, Python %s\n%s\nthe window: "
             "%s MB\n%s\n%s" % (
                 time.strftime("%Y-%m-%d %H:%M:%S"), __version__,
                 platform.platform(), platform.python_version(), what,
                 _memory_mb(None), _workers(), _threads()))
    except Exception:                                   # noqa: BLE001
        pass                        # never a fault of its own


class Watch:
    """Looks whether the window turns over; ``beat`` is its sign of life."""

    def __init__(self) -> None:
        self._beat = time.monotonic()
        self._told = False
        self._over = threading.Event()
        self._file: Optional[Any] = None
        self._thread = threading.Thread(
            target=self._look, name="inventcraft-hang-watch", daemon=True)

    def start(self) -> None:
        try:
            os.makedirs(os.path.dirname(path()), exist_ok=True)
            # a file of its own: it stays open, and is empty but for the
            # one case the thread cannot write down itself
            self._file = open(path() + ".locked", "a", encoding="utf-8")
        except OSError:
            self._file = None
        self._thread.start()

    def beat(self) -> None:
        self._beat = time.monotonic()

    def stop(self) -> None:
        self._over.set()
        if self._file is not None:
            faulthandler.cancel_dump_traceback_later()

    def _put_off(self) -> None:
        if self._file is not None and not self._over.is_set():
            faulthandler.dump_traceback_later(LOCKED, file=self._file)

    def _look(self) -> None:
        last = time.monotonic()
        self._put_off()
        while not self._over.wait(LOOK):
            self._put_off()
            now = time.monotonic()
            if now - last > LOOK * 3:
                # this thread stood still as well: the computer slept, or
                # one long call held everything. The window gets its turn
                # before it is called hung
                self._beat = max(self._beat, now)
            last = now
            still = now - self._beat
            if still > HUNG and not self._told:
                self._told = True
                note("the window has not answered for %d seconds" % still)
            elif self._told and still < LOOK:
                self._told = False
                _put("---- %s  it answers again\n"
                     % time.strftime("%Y-%m-%d %H:%M:%S"))
