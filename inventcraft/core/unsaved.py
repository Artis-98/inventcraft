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

from typing import Any


def note_saved(document: Any) -> None:
    """The document as it is now is what its file says."""
    document._as_saved = document.snapshot()


def look(document: Any) -> bool:
    """Whether there is something to save, marking it where a command
    changed the document and did not say so.  Not to be asked while a
    window is open that is still trying its values out."""
    if document is None:
        return False
    if getattr(document, "modified", False):
        return True
    steps = getattr(document, "_undo", None)
    if not steps:
        return False                    # nothing done to it yet
    was = getattr(document, "_as_saved", None)
    if was is None:
        # as it was before the first command: an assembly's step may carry
        # the files that went with it as well
        was = steps[0][0] if isinstance(steps[0], tuple) else steps[0]
        document._as_saved = was
    if document.snapshot() != was:
        document.modified = True
        return True
    return False
