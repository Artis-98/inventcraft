"""Names written on an agent's picture (idea 258): which part is which,
and which cannot be seen from there."""
from __future__ import annotations

import base64
import unicodedata
import zlib
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from . import labelfont

INK = np.array((24, 30, 38), float) / 255.0
PAPER = np.array((255, 255, 255), float) / 255.0
LINE = np.array((24, 96, 200), float) / 255.0
_SHEET: List[Any] = []


def _glyphs() -> Tuple[np.ndarray, List[int]]:
    if not _SHEET:
        wide = sum(labelfont.WIDTHS)
        sheet = np.frombuffer(zlib.decompress(base64.b64decode(
            labelfont.PIXELS)), np.uint8).reshape(labelfont.HIGH, wide)
        starts = [0]
        for w in labelfont.WIDTHS:
            starts.append(starts[-1] + w)
        _SHEET[:] = [sheet.astype(np.float32) / 255.0, starts]
    return _SHEET[0], _SHEET[1]


def writing(text: str) -> np.ndarray:
    """A line of text as ink, 0 to 1; letters the font has not are written
    without their accents."""
    sheet, starts = _glyphs()
    plain = unicodedata.normalize("NFKD", str(text))
    cells = []
    for c in plain:
        if unicodedata.combining(c):
            continue
        i = ord(c) - 32
        if not 0 <= i < len(labelfont.WIDTHS):
            i = ord("?") - 32
        cells.append(sheet[:, starts[i]:starts[i + 1]])
    return np.hstack(cells) if cells else np.zeros((labelfont.HIGH, 1))


def middle_of(pixels: np.ndarray, width: int) -> Tuple[int, int]:
    """The pixel of a patch that is best pointed at: well inside it, as
    near its middle as it goes. ``pixels`` are indexes into the picture."""
    if len(pixels) > 4000:
        pixels = pixels[::len(pixels) // 4000 + 1]
    x, y = pixels % width, pixels // width
    off = (x - np.median(x)) ** 2 + (y - np.median(y)) ** 2
    k = int(np.argmin(off))
    return int(x[k]), int(y[k])


def write(picture: np.ndarray, tags: Sequence[Dict[str, Any]]) -> None:
    """Each tag ({text, at: [x, y]}) written beside what it names, clear of
    the others, with a line to it where it had to move away."""
    h, w = picture.shape[:2]
    taken: List[Tuple[int, int, int, int]] = []
    dots = [tag["at"] for tag in tags]
    placed = []
    for tag in sorted(tags, key=lambda t: (t["at"][1], t["at"][0])):
        ink = writing(tag["text"])
        bw, bh = ink.shape[1] + 8, ink.shape[0] + 2
        x, y = tag["at"]
        best = None
        for ring in range(0, 16):
            reach = ring * 14
            around = [(0, 0)] if not ring else [
                (reach, -reach // 2), (-reach, -reach // 2),
                (reach, reach // 2), (-reach, reach // 2),
                (0, -reach), (0, reach), (reach, 0), (-reach, 0)]
            for dx, dy in around:
                left = int(min(max(x + dx - bw // 2, 2), max(w - bw - 2, 2)))
                top = int(min(max(y + dy - bh // 2, 2), max(h - bh - 2, 2)))
                box = (left, top, left + bw, top + bh)
                hits = sum(1 for t in taken if box[0] < t[2] + 2
                           and t[0] < box[2] + 2 and box[1] < t[3] + 2
                           and t[1] < box[3] + 2)
                # not on top of what another label points at
                hits += 0.4 * sum(1 for d in dots if d is not tag["at"]
                                  and box[0] <= d[0] <= box[2]
                                  and box[1] <= d[1] <= box[3])
                if best is None or hits < best[0]:
                    best = (hits, box)
            if best[0] == 0:
                break
        taken.append(best[1])
        placed.append((tag, ink, best[1]))
    for tag, _ink, box in placed:
        x, y = tag["at"]
        if not (box[0] <= x <= box[2] and box[1] <= y <= box[3]):
            _line(picture, (min(max(x, box[0]), box[2]),
                            min(max(y, box[1]), box[3])), (x, y))
    for _tag, ink, (x0, y0, x1, y1) in placed:
        area = picture[y0:y1, x0:x1]
        area[:] = area * 0.12 + PAPER * 0.88
        area[0], area[-1], area[:, 0], area[:, -1] = LINE, LINE, LINE, LINE
        spot = area[1:1 + ink.shape[0], 4:4 + ink.shape[1]]
        a = ink[:spot.shape[0], :spot.shape[1], None]
        spot[:] = spot * (1 - a) + INK * a


def _line(picture, a, b) -> None:
    h, w = picture.shape[:2]
    n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))) * 2 + 1
    xs = np.round(np.linspace(a[0], b[0], n)).astype(int)
    ys = np.round(np.linspace(a[1], b[1], n)).astype(int)
    picture[ys.clip(0, h - 1), xs.clip(0, w - 1)] = LINE
    for ox in (-2, -1, 0, 1, 2):
        for oy in (-2, -1, 0, 1, 2):
            if ox * ox + oy * oy < 6:
                picture[min(max(b[1] + oy, 0), h - 1),
                        min(max(b[0] + ox, 0), w - 1)] = LINE
