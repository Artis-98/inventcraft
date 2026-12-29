"""Whether a document has changes that are not in its file.

Each command that changes one says so itself, by setting ``modified``. One
that forgot to lost the work: a feature's window changed its feature, OK
closed it, nothing asked on closing and Save All passed it by (to 0.6.7).
So the document is also compared with what it was: every command keeps a
step for Ctrl+Z before it changes anything, and a document that has such a
step and is no longer as it was opened or last saved is a changed one.

Opening an old file, or building it again, keeps no such step, and so is
never taken for a change.
"""

from __future__ import annotations

import json
from typing import Any

# millimetres, or radians: what solving an assembly once more may move a
# component by without anybody having changed it
ROUND_OFF = 1e-7


def note_saved(document: Any) -> None:
    """The document as it is now is what its file says."""
    document._as_saved = document.snapshot()
    document._clean_step = None
    document._saves = getattr(document, "_saves", 0) + 1


def _alike(a: Any, b: Any) -> bool:
    """The same, but for round off."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(
            _alike(a[key], b[key]) for key in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_alike, a, b))
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(a - b) <= ROUND_OFF
    return a == b


def step_kept(document: Any, state: str) -> None:
    """A command has kept its step for Ctrl+Z: where the document had
    nothing to save until now, that is what it goes back to if the command
    changes nothing after all."""
    document._clean_step = None if getattr(document, "modified", False) \
        else state


def changed_beside(document: Any) -> None:
    """Marked for what its file holds and a step for Ctrl+Z does not, the
    lines a view was drawn with: comparing the two would find nothing."""
    document.modified = True
    document._clean_step = None


def _nothing_done(document: Any) -> bool:
    """Whether the command that marked it left it as it was: OK in a window
    with nothing changed is no change.  Asked until something has."""
    was = getattr(document, "_clean_step", None)
    if was is None:
        return False
    now = document.snapshot()
    if now == was or _alike(json.loads(now), json.loads(was)):
        return True
    document._clean_step = None
    return False


def look(document: Any) -> bool:
    """Whether there is something to save, marking it where a command
    changed the document and did not say so.  Not to be asked while a
    window is open that is still trying its values out."""
    if document is None:
        return False
    if getattr(document, "modified", False):
        if not _nothing_done(document):
            return True
        document.modified = False
        # what marks it after this has a step, or a reason, of its own
        document._clean_step = None
        # not done yet: an earlier command may have changed it and not said
        # so, and at closing there is no second look
    steps = getattr(document, "_undo", None)
    if not steps:
        return False                    # nothing done to it yet
    was = getattr(document, "_as_saved", None)
    if was is None:
        # as it was before the first command: an assembly's step may carry
        # the files that went with it as well
        was = steps[0][0] if isinstance(steps[0], tuple) else steps[0]
        document._as_saved = was
    now = document.snapshot()
    if now != was and not _alike(json.loads(now), json.loads(was)):
        document.modified = True
        return True
    return False
