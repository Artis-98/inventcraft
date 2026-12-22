"""Draw the bump maps of the plain finishes: what a painted, moulded, cast,
brushed or printed surface feels like.

    .venv/Scripts/python.exe tools/make_bumps.py

Each is a seamless grey height map, 512 pixels, light standing proud,
drawn from numbers here; the size it is laid at is beside its use in
core/materials.py.
"""
import os

import numpy as np
from PIL import Image

from make_textures import N, OUT as TEXTURES, noise

OUT = os.path.join(TEXTURES, "bumps")
Y, X = np.mgrid[0:N, 0:N] / N


def band(low, high, seed, stretch=(1.0, 1.0)):
    """Seamless noise of features between ``low`` and ``high`` to a tile."""
    r = np.random.default_rng(seed)
    fy = np.fft.fftfreq(N)[:, None] * N * stretch[1]
    fx = np.fft.fftfreq(N)[None, :] * N * stretch[0]
    f = np.hypot(fx, fy)
    keep = np.exp(-(f / high) ** 4) * (1 - np.exp(-(f / low) ** 4))
    v = np.real(np.fft.ifft2(np.fft.fft2(r.normal(size=(N, N))) * keep))
    return v / (v.std() or 1)


def spots(count, small, large, seed):
    """Round domes strewn about, sizes in parts of a tile."""
    r = np.random.default_rng(seed)
    out = np.zeros((N, N))
    for _ in range(count):
        cx, cy, s = r.random(), r.random(), r.uniform(small, large)
        dx = (X - cx + 0.5) % 1 - 0.5
        dy = (Y - cy + 0.5) % 1 - 0.5
        out = np.maximum(out, np.sqrt(np.clip(
            1 - (dx * dx + dy * dy) / (s * s), 0, None)) * s / large)
    return out


def carbon():
    """Two over two twill, eight tows across."""
    k = 8
    i, j = np.floor(X * k).astype(int), np.floor(Y * k).astype(int)
    over = (i + j) % 4 < 2
    across = np.sqrt(np.clip(1 - (2 * (X * k % 1) - 1) ** 2, 0, 1))
    along = np.sqrt(np.clip(1 - (2 * (Y * k % 1) - 1) ** 2, 0, 1))
    fibre = 0.05 * np.where(over, np.sin(2 * np.pi * X * k * 9),
                            np.sin(2 * np.pi * Y * k * 9))
    return np.where(over, across, along) + fibre


def layers():
    """Printed layers seen from the side: rounded beads, a little uneven."""
    k = 16
    wave = np.sqrt(np.clip(1 - (2 * (Y * k % 1) - 1) ** 2, 0, 1))
    return wave + 0.05 * band(2, 14, 5, (4, 1))


MAPS = {
    # sprayed gloss: low rounded swells, no sharp edges
    "orange-peel": lambda: np.tanh(band(9, 22, 1) * 0.8),
    # powder: the same, tighter and rougher
    "powder-coat": lambda: np.tanh(band(16, 44, 2)) + 0.15 * band(60, 130, 3),
    # rolled or brushed on: matt paint
    "paint-matte": lambda: band(30, 110, 4) + 0.4 * band(8, 20, 6),
    # a satin sheet: fine scratches one way
    "brushed": lambda: band(60, 220, 7, (40, 1)),
    # ground, then polished: what is left of it
    "polished": lambda: band(40, 160, 8, (20, 1)) + 0.5 * band(3, 8, 9),
    # blasted, then anodised
    "bead-blast": lambda: -spots(1500, 0.008, 0.02, 10)
    + 0.05 * band(50, 160, 11),
    # sand cast
    "cast": lambda: band(20, 70, 12) + 0.6 * band(6, 16, 13)
    + 0.4 * band(90, 200, 14),
    # a spark eroded mould, as plastics come out of
    "moulded": lambda: np.tanh(band(28, 75, 15) * 1.3),
    # leathery mould grain
    "rubber": lambda: np.minimum(np.abs(band(14, 30, 16)), 1.2)
    + 0.1 * band(70, 160, 17),
    "print-layers": layers,
    "carbon-twill": carbon,
    # sanded board, pressed fibre
    "sanded": lambda: band(40, 150, 18, (14, 1)) + 0.4 * band(60, 160, 19),
    "fibreboard": lambda: band(35, 120, 20, (4, 1))
    + band(35, 120, 21, (1, 4)),
    "frosted": lambda: band(60, 170, 22),
}


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, draw in MAPS.items():
        v = draw()
        low, high = np.percentile(v, (0.2, 99.8))
        v = ((v - low) / (high - low)).clip(0, 1)
        path = os.path.join(OUT, name + ".png")
        Image.fromarray((v * 255).round().astype(np.uint8)).save(
            path, optimize=True)
        print("  %s %d KB" % (name, os.path.getsize(path) // 1024))
    # the weave's own picture: the tows one way catch the light
    k = 8
    over = (np.floor(X * k) + np.floor(Y * k)) % 4 < 2
    v = np.where(over, 62, 34) * (0.55 + 0.45 * carbon().clip(0, 1))
    Image.fromarray(np.dstack([v, v * 1.03, v * 1.08]).clip(0, 255).astype(
        np.uint8)).save(os.path.join(TEXTURES, "carbon-twill.png"),
                        optimize=True)


if __name__ == "__main__":
    main()
