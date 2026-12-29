"""What a build did that its numbers do not show: holes and copies of which
some cut nothing, and a solid that came apart.

A cut that misses altogether is said by the rebuild and by build().  One
hole of six beside the plate was not: the volume went down and the answer
was ok, with a hole less in the metal.
"""

from __future__ import annotations

from typing import Any, Collection, Dict, List

from ..core import kernel
from ..core.document import Document

# comparing a piece with the body takes a cut of its own; past these only
# the pieces outside the body's box are found
MOST_PIECES = 24
MOST_FACES = 2000


def _outside(piece, body) -> bool:
    a, b = kernel.bounding_box(piece), kernel.bounding_box(body)
    return any(a[i + 3] < b[i] or b[i + 3] < a[i] for i in range(3))


def lost_cuts(d: Document, closely: Collection[int] = ()) -> Dict[int, str]:
    """By feature: how many of the pieces it cuts with meet no material, in
    words.  ``closely`` are the features looked at beyond their boxes."""
    from ..core.features import CUT, _overlaps
    out: Dict[int, str] = {}
    bodies: List[Any] = []
    for f in d.features:
        held = None if f.suppressed else d._built.get(f.id)
        if not held:
            continue
        state = held[0][1]
        before, bodies = bodies, [s for _n, s in state.bodies
                                  if s is not None and not s.IsNull()]
        tool = state.tools.get(f.id)
        if not before or not tool or tool[1] != CUT:
            continue
        pieces = kernel.solids(tool[0])
        if len(pieces) < 2:
            continue
        exact = (f.id in closely and len(pieces) <= MOST_PIECES
                 and sum(len(kernel.faces(b)) for b in before) <= MOST_FACES)
        gone = [p for p in pieces if all(
            _outside(p, b) or (exact and not _overlaps(b, p))
            for b in before)]
        if not gone or len(gone) == len(pieces):
            continue
        at = []
        for p in gone[:3]:
            box = kernel.bounding_box(p)
            at.append("[%s]" % ", ".join(
                "%g" % (round((box[i] + box[i + 3]) / 2.0, 2) + 0.0)
                for i in range(3)))
        out[f.id] = "%s: %d of its %d cuts meet no material, around %s%s" % (
            f.name, len(gone), len(pieces), ", ".join(at),
            " ..." if len(gone) > 3 else "")
    return out


def pieces_of(d: Document) -> Dict[str, int]:
    """How many separate pieces each solid of the part is."""
    return {b.name: len(kernel.solids(b.shape)) for b in d.bodies if b.valid}


def came_apart(before: Dict[str, int], after: Dict[str, int]) -> List[str]:
    return ["%s came apart: it was one piece and is now %d that do not touch"
            % (name, count) for name, count in after.items()
            if count > 1 and before.get(name) == 1]
