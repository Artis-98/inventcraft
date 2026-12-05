"""Draw the textures that ship with InventCraft's appearances.

    .venv/Scripts/python.exe tools/make_textures.py

Every one is drawn here from numbers, so nothing is borrowed and the set
can be made again or changed: seamless tiles, 512 pixels, laid at the
appearance's tile size in millimetres.
"""
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "inventcraft", "ui", "assets",
                   "textures")
N = 512
rng = np.random.default_rng(7)


def noise(size=N, scale=8, octaves=5, seed=0, stretch=(1, 1)):
    """Periodic fractal noise in 0..1: smooth random fields summed over
    octaves, built in frequency space so the tile wraps without a seam."""
    r = np.random.default_rng(seed)
    out = np.zeros((size, size))
    amp = 1.0
    for o in range(octaves):
        f = scale * 2 ** o
        field = r.normal(size=(size, size))
        fy = np.fft.fftfreq(size)[:, None] * size / stretch[1]
        fx = np.fft.fftfreq(size)[None, :] * size / stretch[0]
        keep = np.exp(-(fx ** 2 + fy ** 2) / (2 * f ** 2))
        smooth = np.real(np.fft.ifft2(np.fft.fft2(field) * keep))
        smooth = (smooth - smooth.min()) / (np.ptp(smooth) or 1)
        out += amp * smooth
        amp *= 0.5
    return (out - out.min()) / (np.ptp(out) or 1)


def colourise(v, a, b):
    a, b = np.array(a, float), np.array(b, float)
    return (a + (b - a) * v[..., None]).clip(0, 255).astype(np.uint8)


def save(name, arr):
    os.makedirs(OUT, exist_ok=True)
    Image.fromarray(arr).save(os.path.join(OUT, name), optimize=True)
    print("  " + name)


def brick():
    """Running bond: four bricks across, eight courses, mortar between.
    215 x 65 bricks with 10 mm joints; the tile is 900 x 600 mm drawn
    square, which the appearance's scale and the faces stretch."""
    img = np.zeros((N, N, 3), np.uint8)
    mortar = colourise(noise(seed=3, scale=40, octaves=3), (176, 170, 158),
                       (208, 203, 192))
    img[:] = mortar
    courses, across = 8, 4
    ch, bw = N // courses, N // across
    joint = 6
    for c in range(courses):
        y0 = c * ch
        shift = (bw // 2) * (c % 2)
        for b in range(-1, across + 1):
            x0 = b * bw + shift
            tone = rng.uniform(0.75, 1.15)
            base = np.array([150, 62, 44]) * tone
            hi = np.array([186, 92, 62]) * tone
            field = noise(seed=100 + c * 10 + b, scale=24, octaves=4)
            tile = colourise(field, base, hi)
            for y in range(y0 + joint // 2, y0 + ch - joint // 2):
                for x in (range(x0 + joint // 2, x0 + bw - joint // 2)):
                    xx = x % N
                    img[y % N, xx] = tile[y % N, xx]
    return img


def tiles(colour=(236, 236, 232), grout=(160, 160, 155), n=2, seed=11,
          edge=(210, 210, 205)):
    """Square ceramic tiles, n across, grout lines, a soft bevel."""
    img = np.zeros((N, N, 3), np.uint8)
    img[:] = grout
    t = N // n
    g = 5
    for i in range(n):
        for j in range(n):
            field = noise(seed=seed + i * n + j, scale=30, octaves=3)
            tile = colourise(field * 0.35, colour,
                             np.array(colour) * 0.93)
            y0, x0 = i * t + g // 2, j * t + g // 2
            img[y0:y0 + t - g, x0:x0 + t - g] = tile[y0:y0 + t - g,
                                                     x0:x0 + t - g]
            img[y0:y0 + 3, x0:x0 + t - g] = edge
            img[y0:y0 + t - g, x0:x0 + 3] = edge
    return img


def wood(base, light, dark, seed, rings=18):
    """Long grain across the tile: straight streaks of earlywood and
    latewood that drift a little, as a sawn board shows."""
    r = np.random.default_rng(seed)
    y = np.arange(N)[:, None] / N
    drift = (noise(seed=seed, scale=2, octaves=2) - 0.5) * 0.06
    yy = (y + drift) % 1.0
    # a row profile: rings with uneven widths, fine streaks between
    rows = np.zeros(N * 4)
    pos = 0
    while pos < len(rows):
        width = int(r.uniform(0.6, 1.4) * len(rows) / rings)
        late = max(2, int(width * r.uniform(0.15, 0.3)))
        rows[pos:pos + width - late] = r.uniform(0.55, 0.8)
        rows[pos + width - late:pos + width] = r.uniform(0.05, 0.25)
        pos += width
    rows = np.convolve(rows, np.ones(5) / 5, mode="same")
    streak = r.uniform(-0.08, 0.08, len(rows))
    rows = (rows + np.convolve(streak, np.ones(3) / 3, mode="same")).clip(0, 1)
    idx = (yy * len(rows)).astype(int) % len(rows)
    v = rows[idx] * np.ones((1, N))
    v = v * 0.85 + noise(seed=seed + 1, scale=40, octaves=3) * 0.15
    img = colourise(v, dark, light).astype(float)
    img = img * 0.85 + np.array(base, float) * 0.15
    return img.clip(0, 255).astype(np.uint8)


def concrete():
    v = noise(seed=21, scale=6, octaves=6)
    img = colourise(v, (148, 145, 138), (192, 189, 181))
    speck = rng.random((N, N)) > 0.992
    img[speck] = (110, 108, 104)
    return img


def checker_plate():
    """Steel tread plate: raised lozenges at right angles in a lattice,
    lit from the top left."""
    base = colourise(noise(seed=31, scale=20, octaves=4), (128, 133, 137),
                     (156, 161, 165))
    im = Image.fromarray(base)
    d = ImageDraw.Draw(im)
    step = N // 4
    for i in range(5):
        for j in range(5):
            for dx, dy, flat in ((0, 0, (i + j) % 2 == 0),
                                 (step // 2, step // 2, (i + j) % 2 == 1)):
                x, y = j * step + dx, i * step + dy
                w, h = (42, 13) if flat else (13, 42)
                for ox in (-N, 0, N):
                    for oy in (-N, 0, N):
                        X, Y = x + ox, y + oy
                        d.ellipse((X - w + 3, Y - h + 3, X + w + 3, Y + h + 3),
                                  fill=(88, 92, 96))
                        d.ellipse((X - w, Y - h, X + w, Y + h),
                                  fill=(200, 204, 208))
                        d.ellipse((X - w + 4, Y - h + 4, X + w - 2, Y + h - 2),
                                  fill=(176, 181, 185))
    return np.array(im.filter(ImageFilter.GaussianBlur(0.7)))


if __name__ == "__main__":
    save("brick.png", brick())
    save("tiles-white.png", tiles())
    save("tiles-terracotta.png", tiles((184, 96, 62), (120, 110, 100),
                                       2, 41, (170, 86, 55)))
    save("plywood-birch.png", wood((220, 190, 140), (236, 214, 176),
                                   (200, 166, 118), seed=51, rings=26))
    save("oak.png", wood((176, 128, 78), (196, 146, 92), (128, 86, 48),
                         seed=61, rings=14))
    save("concrete.png", concrete())
    save("checker-plate.png", checker_plate())
