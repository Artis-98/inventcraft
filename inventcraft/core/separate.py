"""Display Separate Colors: the parts of an assembly, or the bodies of a
part, told apart by a colour each, as Inventor's View tab does it.

Only how it is looked at: no appearance, no file and no export changes.
The ways: each unique component or each component of the assembly itself;
each unique part or each part, sub-assemblies opened; each unique body or
each body, for parts of several bodies.  "Unique" gives everything that is
the same one colour wherever it is.
"""
from __future__ import annotations

import colorsys
import os
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

UNIQUE_TOP, TOP, UNIQUE_PART, PART, UNIQUE_BODY, BODY = MODES = (
    "unique_component", "component", "unique_part", "part", "unique_body",
    "body")

# the first few, picked to be far apart; after them the wheel goes on
FIRST = ("#f2b632", "#4cb8d4", "#e0635c", "#7cbf5a", "#a06cd0", "#f08a3c",
         "#4f7fd9", "#e58ab8", "#3fae92", "#b58a5a", "#c9d14a", "#8a94a6")


class Paint(NamedTuple):
    """A look that is a colour and nothing else."""

    colour: str


def colour(n: int) -> str:
    """The colour of the n-th thing; no two in a few hundred the same."""
    if n < len(FIRST):
        return FIRST[n]
    k = n - len(FIRST)
    r, g, b = colorsys.hls_to_rgb((0.09 + k * 0.6180339887) % 1.0,
                                  (0.62, 0.48, 0.74)[k % 3],
                                  (0.62, 0.45)[k // 3 % 2])
    return "#%02x%02x%02x" % tuple(int(round(c * 255)) for c in (r, g, b))


def check(mode: str) -> str:
    mode = str(mode or "").strip().lower()
    if mode in ("off", "none"):
        mode = ""
    if mode and mode not in MODES:
        raise ValueError("separate colours: %s or off, not %r" % (
            ", ".join(MODES), mode))
    return mode


def _children(shape) -> List[Any]:
    from OCP.TopAbs import TopAbs_COMPOUND
    from OCP.TopoDS import TopoDS_Iterator
    if shape is None or shape.IsNull() \
            or shape.ShapeType() != TopAbs_COMPOUND:
        return []
    out, it = [], TopoDS_Iterator(shape)
    while it.More():
        out.append(it.Value())
        it.Next()
    return out


class _Colours:
    """A colour for each new key, in the order they are met."""

    def __init__(self) -> None:
        self.held: Dict[Any, str] = {}

    def of(self, key) -> str:
        if key not in self.held:
            self.held[key] = colour(len(self.held))
        return self.held[key]

    def new(self) -> str:
        return self.of(("one", len(self.held)))


def assembly(doc, mode: str) -> Dict[int, Any]:
    """For each component its colour, or for one drawn in several a list
    that follows its compound: a Paint for a piece, a list for a piece that
    has pieces."""
    kept, library, out = _Colours(), doc.library, {}

    def bodies(shape, path):
        pieces = _children(shape)
        if len(pieces) < 2:
            return Paint(kept.of((path, 0)) if mode == UNIQUE_BODY
                         else kept.new())
        return [Paint(kept.of((path, i)) if mode == UNIQUE_BODY
                      else kept.new()) for i in range(len(pieces))]

    def tree(shape, path, depth):
        members = library._members.get(library._key(path)) if path else None
        pieces = _children(shape) if members else []
        # a hole cut through a sub-assembly can leave another compound than
        # its parts': then it is one thing
        if members and depth < 8 and len(pieces) == len(members):
            return [tree(piece, member, depth + 1) if member else None
                    for piece, member in zip(pieces, members)]
        key = library._key(path) if path else id(shape)
        if mode in (UNIQUE_BODY, BODY):
            return bodies(shape, key)
        return Paint(kept.of(key) if mode == UNIQUE_PART else kept.new())

    for occ in doc.occurrences:
        if occ.suppressed or occ.shape is None:
            continue
        path = doc.component_path(occ) or occ.ref.path
        if mode == TOP:
            got = Paint(kept.new())
        elif mode == UNIQUE_TOP:
            got = Paint(kept.of((os.path.normcase(path), occ.state_key)))
        else:
            got = tree(occ.shape, path, 0)
        out[occ.id] = got
    return out


def part(doc) -> List[Tuple[str, Any, str]]:
    """(name, body, colour) for each body of a part."""
    kept = _Colours()
    out = []
    for body in doc.bodies:
        if not body.valid:
            continue
        # counted hidden or not: showing one changes no other's colour
        tint = kept.of(body.name)
        if body.name not in doc.hidden_bodies \
                and not doc.is_print_area(body.name):
            out.append((body.name, body.shape, tint))
    return out


def flat(shape, got) -> List[Tuple[Any, str]]:
    """A component's (piece, colour) pairs, pieces of pieces included."""
    if isinstance(got, Paint):
        return [(shape, got.colour)]
    out = []
    for piece, own in zip(_children(shape), got or ()):
        if own is not None:
            out += flat(piece, own)
    return out


def drawn(doc, mode: str) -> List[Dict[str, Any]]:
    """What a picture draws, each thing in its colour."""
    from dataclasses import replace
    from .materials import Appearance
    plain = Appearance()
    if not hasattr(doc, "occurrences"):
        return [{"name": n, "shape": s, "look": replace(plain, colour=c)}
                for n, s, c in part(doc)]
    colours, out = assembly(doc, mode), []
    for occ in doc.occurrences:
        if occ.id not in colours or not occ.visible:
            continue
        out += [{"name": occ.label, "shape": s, "look": replace(
            plain, colour=c)} for s, c in flat(occ.placed(),
                                               colours[occ.id])]
    return out


def mode_of(doc: Optional[Any]) -> str:
    return getattr(doc, "separate_colours", "") if doc is not None else ""
