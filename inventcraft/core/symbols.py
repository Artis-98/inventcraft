"""Symbols of one's own for drawings: a sketch drawn once on a sheet, kept
under a name, and stamped wherever it is wanted.

A symbol is kept as what it draws, lines and texts round its own middle in
sheet millimetres.  The ones kept are in a file of this computer's; a
drawing that uses one takes its own copy along, so it looks the same
wherever it is opened, and goes on doing so if the kept one is changed.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Sequence, Tuple

from . import prefs

FILE_NAME = "symbols.json"


def path() -> str:
    return prefs.config_path(FILE_NAME)


def clean(raw: Any) -> Dict[str, Any]:
    """A symbol as it should be, whatever a file says it is."""
    raw = raw if isinstance(raw, dict) else {}
    lines = [[float(c) for c in line[:4]] for line in raw.get("lines") or []
             if len(line) >= 4]
    texts = [[float(t[0]), float(t[1]), float(t[2]), str(t[3]), bool(t[4]),
              bool(t[5]), str(t[6])] for t in raw.get("texts") or []
             if len(t) >= 7]
    size = [float(v) for v in raw.get("size") or (10.0, 10.0)][:2]
    return {"lines": lines, "texts": texts, "size": size}


def kept() -> Dict[str, Dict[str, Any]]:
    """The symbols of this computer, by name."""
    try:
        with open(path(), encoding="utf-8") as fh:
            held = json.load(fh)
        return {str(k): clean(v) for k, v in held.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def _write(held: Dict[str, Dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    if os.path.exists(path()):
        try:
            with open(path(), encoding="utf-8") as fh:
                json.load(fh)
        except ValueError:
            # what cannot be read is put aside, never written over
            os.replace(path(), path() + ".broken")
    beside = path() + ".new"
    with open(beside, "w", encoding="utf-8") as fh:
        json.dump(held, fh, ensure_ascii=False)
    os.replace(beside, path())


def keep(name: str, symbol: Dict[str, Any]) -> str:
    name = " ".join(str(name).split())[:60]
    if not name:
        raise ValueError("a symbol needs a name")
    _write({**kept(), name: clean(symbol)})
    return name


def forget(name: str) -> None:
    _write({k: v for k, v in kept().items() if k != name})


def of_drawn(pieces: Sequence[Sequence[float]], texts: Sequence) -> Dict[
        str, Any]:
    """A symbol from what a sketch draws, moved to its own middle."""
    xs: List[float] = []
    ys: List[float] = []
    for x1, y1, x2, y2 in pieces:
        xs += [x1, x2]
        ys += [y1, y2]
    for x, y, size, words, *_rest in texts:
        rows = str(words).split("\n")
        xs += [x, x + max(len(r) for r in rows) * size * 0.55]
        ys += [y - (len(rows) - 1) * size * 1.2, y + size * 0.75]
    if not xs:
        raise ValueError("there is nothing drawn in it")
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    return {"lines": [[round(a - cx, 4), round(b - cy, 4), round(c - cx, 4),
                       round(d - cy, 4)] for a, b, c, d in pieces],
            "texts": [[round(t[0] - cx, 4), round(t[1] - cy, 4), t[2],
                       str(t[3]), bool(t[4]), bool(t[5]), str(t[6] or "")]
                      for t in texts],
            "size": [round(max(xs) - min(xs), 3),
                     round(max(ys) - min(ys), 3)]}


def reach(symbol: Dict[str, Any], turn: float = 0.0,
          grow: float = 1.0) -> Tuple[float, float]:
    """Half its width and height as it stands, turned and grown."""
    import math
    w, h = (v * grow / 2.0 for v in symbol["size"])
    c, s = abs(math.cos(math.radians(turn))), abs(math.sin(
        math.radians(turn)))
    return w * c + h * s, w * s + h * c
