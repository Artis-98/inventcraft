"""Shared software depth buffer and PNG writer for view rendering."""

import struct
import zlib
from typing import Optional

import numpy as np

FRAGMENTS = 2_000_000  # pixels processed at once to bound the memory


class Buffer:
    """What is nearest at each pixel: depth, normal, whose, and whether
    it is the inside of something cut open."""

    def __init__(self, width: int, height: int) -> None:
        self.w, self.h = width, height
        count = width * height
        self.depth = np.full(count, -np.inf, np.float32)
        self.normal = np.zeros((count, 3), np.float32)
        self.who = np.full(count, -1, np.int32)
        self.inside = np.zeros(count, bool)
        # how many more backs than fronts a ray meets: for capping a cut
        self.turns: Optional[np.ndarray] = None

    def draw(self, xyz: np.ndarray, normals: np.ndarray, tri: np.ndarray,
             who: int, clip: Optional[np.ndarray] = None,
             behind: Optional["Buffer"] = None, lift: float = 0.0) -> None:
        """Triangles in pixels (x, y down, z towards the viewer).

        ``clip`` is how far each point is past the section plane. Only
        what is in front of ``behind`` is drawn."""
        a, b, c = xyz[tri[:, 0]], xyz[tri[:, 1]], xyz[tri[:, 2]]
        low = np.minimum(np.minimum(a, b), c)
        high = np.maximum(np.maximum(a, b), c)
        first = np.maximum(np.ceil(low[:, 1] - 0.5), 0).astype(np.int64)
        # half open, so two triangles never both own a pixel on their edge
        last = np.minimum(np.ceil(high[:, 1] - 0.5) - 1,
                          self.h - 1).astype(np.int64)
        area = ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1])
                - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
        keep = np.nonzero((last >= first) & (np.abs(area) > 1e-12)
                          & (high[:, 0] >= 0) & (low[:, 0] < self.w))[0]
        if not len(keep):
            return
        rows = last[keep] - first[keep] + 1
        across = np.minimum(high[keep, 0] - low[keep, 0], self.w) + 1.0
        load = np.cumsum(rows * across)
        marks = np.searchsorted(
            load, np.arange(FRAGMENTS, load[-1], FRAGMENTS))
        for part in np.split(keep, np.unique(marks)):
            if len(part):
                self._fill(a[part], b[part], c[part], area[part],
                           first[part], last[part] - first[part] + 1,
                           normals, tri[part], who, clip, behind, lift)

    def _fill(self, a, b, c, area, first, rows, normals, tri, who, clip,
              behind, lift) -> None:
        # a span per row of each triangle, from its three edges
        t = np.repeat(np.arange(len(a)), rows)
        step = np.arange(len(t)) - np.repeat(np.cumsum(rows) - rows, rows)
        row = first[t] + step
        y = row + 0.5
        left = np.full(len(t), -0.5)
        right = np.full(len(t), self.w + 0.5)
        sign = np.sign(area)[t]
        for p, q in ((a, b), (b, c), (c, a)):
            dx, dy = (q[t, 0] - p[t, 0]) * sign, (q[t, 1] - p[t, 1]) * sign
            # inside is dx * (y - py) - dy * (x - px) >= 0
            room = dx * (y - p[t, 1])
            with np.errstate(divide="ignore", invalid="ignore"):
                at = p[t, 0] + room / dy
            up, down = dy > 0, dy < 0
            right[up] = np.minimum(right[up], at[up])
            left[down] = np.maximum(left[down], at[down])
            right[(dy == 0) & (room < 0)] = -1.0
        start = np.maximum(np.ceil(left - 0.5), 0)
        stop = np.minimum(np.ceil(right - 0.5) - 1, self.w - 1)
        count = np.maximum(stop - start + 1, 0).astype(np.int64)
        if not count.sum():
            return
        span = np.repeat(np.arange(len(t)), count)
        x = (start[span].astype(np.int64) + np.arange(len(span))
             - np.repeat(np.cumsum(count) - count, count))
        t, row = t[span], row[span]
        px, py = x + 0.5, row + 0.5
        u = ((b[t, 0] - px) * (c[t, 1] - py)
             - (b[t, 1] - py) * (c[t, 0] - px)) / area[t]
        v = ((c[t, 0] - px) * (a[t, 1] - py)
             - (c[t, 1] - py) * (a[t, 0] - px)) / area[t]
        w = 1.0 - u - v
        depth = u * a[t, 2] + v * b[t, 2] + w * c[t, 2] + lift
        pixel = row * self.w + x
        good = depth > self.depth[pixel]
        if behind is not None:
            good &= depth > behind.depth[pixel]
        if clip is not None:
            past = (u * clip[tri[t, 0]] + v * clip[tri[t, 1]]
                    + w * clip[tri[t, 2]])
            kept = past <= 0
            good &= kept
            if self.turns is not None:
                facing = np.where(area[t[kept]] > 0, 1, -1)
                self.turns += np.bincount(
                    pixel[kept], facing, len(self.turns)).astype(np.int16)
        pick = np.nonzero(good)[0]
        if not len(pick):
            return
        order = np.lexsort((-depth[pick], pixel[pick]))
        pick = pick[order]
        at = pixel[pick]
        head = np.concatenate(([True], at[1:] != at[:-1]))
        pick, at = pick[head], at[head]
        t = t[pick]
        self.depth[at] = depth[pick]
        self.normal[at] = (u[pick, None] * normals[tri[t, 0]]
                           + v[pick, None] * normals[tri[t, 1]]
                           + w[pick, None] * normals[tri[t, 2]])
        self.who[at] = who
        self.inside[at] = False

    def cap(self, depth: np.ndarray, normal: np.ndarray, who: int) -> None:
        """Close what the section cut open: where a ray reaches the plane
        inside a solid, the plane is what is seen."""
        at = np.nonzero((self.turns > 0) & (depth > self.depth))[0]
        self.depth[at] = depth[at]
        self.normal[at] = normal
        self.who[at] = who
        self.inside[at] = True
        self.turns[:] = 0


def png(image: np.ndarray) -> bytes:
    height, width, channels = image.shape
    moved = image.copy()
    moved[:, 1:] = image[:, 1:] - image[:, :-1]     # the "sub" filter
    raw = np.hstack((np.ones((height, 1), np.uint8),
                     moved.reshape(height, width * channels))).tobytes()

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 6 if channels == 4 else 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
