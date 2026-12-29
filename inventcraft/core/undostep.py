"""Undo and Redo as they were, for a window that is cancelled.

A command that opens a window keeps its step for Ctrl+Z first, and drops
what could be redone.  Cancelled, nothing has been done: that step would be
a Ctrl+Z that does nothing, and what could be redone was lost for looking.
So what stood there before the step is held here until the next one, the
window takes it when it opens, and Cancel puts it back.
"""

from __future__ import annotations

import json
from typing import Any, List, Optional

from . import unsaved


class Before:
    """A document's Undo and Redo, and its mark for something to save, as
    they stand before a step for ``state`` is kept."""

    def __init__(self, document: Any, state: Optional[str]) -> None:
        self.state = state
        self.undo: List[Any] = list(document._undo)
        self.redo: List[Any] = list(document._redo)
        self.after: Optional[List[Any]] = None
        self.modified = bool(getattr(document, "modified", False))
        self.clean = getattr(document, "_clean_step", None)
        self.saves = getattr(document, "_saves", 0)


def pushed(document: Any, before: Before) -> None:
    """The step is kept."""
    before.after = list(document._undo)
    document._before_step = before


def opened(document: Any, snapshot: str) -> Before:
    """What Cancel goes back to, for a window that opens on a document that
    was ``snapshot``.  Only a step kept for that very state, with nothing
    after it, is the window's own; any other is somebody's work, and
    stays."""
    held = getattr(document, "_before_step", None)
    if held is not None and held.state is not None \
            and held.state == snapshot and held.after == document._undo \
            and not document._redo:
        return held
    return Before(document, snapshot)


def back(document: Any, before: Before) -> None:
    """The window is cancelled, and the document put back and built: Undo,
    Redo and the mark are as they were before it opened."""
    document._undo[:] = before.undo
    document._redo[:] = before.redo
    now = document.snapshot()
    if getattr(document, "_saves", 0) != before.saves:
        # saved with the window open: the file has what the window was
        # trying out, or was brought up to date
        document.modified = not _alike(now, document._as_saved)
        document._clean_step = None
    elif _alike(now, before.state):
        document.modified = before.modified
        document._clean_step = before.clean
    if hasattr(document, "_settled"):
        # a change after this without a step of its own is told from here
        document._settled = now


def _alike(one: str, other: str) -> bool:
    return one == other or unsaved._alike(json.loads(one), json.loads(other))
