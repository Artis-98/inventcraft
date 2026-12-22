"""Section views kept by name in a part's or assembly's file.

A kept section is one cut (half) or two (quarter, three_quarter).  A cut is
the plane it was put at, the way it keeps, and how far it was then moved,
turned and flipped, so it can be taken up again just as it was left.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Tuple

VECTORS = ("origin", "normal", "xdir", "keep")


def read(data: Any) -> Dict[str, Dict[str, Any]]:
    """What a file holds, minus anything that is not a section."""
    out: Dict[str, Dict[str, Any]] = {}
    for name, held in (data.items() if isinstance(data, dict) else ()):
        try:
            cuts = []
            for c in held["cuts"][:2]:
                cut = {k: [float(x) for x in c[k]] for k in VECTORS}
                if any(len(v) != 3 for v in cut.values()):
                    raise ValueError(name)
                cut.update(offset=float(c.get("offset", 0)),
                           angle=float(c.get("angle", 0)),
                           flipped=bool(c.get("flipped")))
                cuts.append(cut)
            if cuts:
                out[str(name)] = {"kind": str(held.get("kind", "half")),
                                  "cuts": cuts}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def turn(v, axis, degrees: float) -> Tuple[float, float, float]:
    """A direction turned about another, right-handed."""
    size = math.sqrt(sum(c * c for c in axis)) or 1.0
    k = [c / size for c in axis]
    a = math.radians(degrees)
    cross = (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2],
             k[0] * v[1] - k[1] * v[0])
    dot = sum(k[i] * v[i] for i in range(3))
    return tuple(v[i] * math.cos(a) + cross[i] * math.sin(a)
                 + k[i] * dot * (1 - math.cos(a)) for i in range(3))


def frame(cut: Dict[str, Any]):
    """Where a cut is: (origin, the normal of the side that is kept)."""
    keep = cut["keep"]
    n = tuple(keep)
    if cut["angle"]:
        n = turn(n, cut["xdir"], cut["angle"])
    if cut["flipped"]:
        n = tuple(-c for c in n)
    # moved along the way it faced as first picked, so a typed distance
    # means the same thing whichever side is kept
    return (tuple(cut["origin"][i] + keep[i] * cut["offset"]
                  for i in range(3)), n)
