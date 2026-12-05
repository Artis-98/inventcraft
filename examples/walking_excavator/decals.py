"""The walking excavator's decals: the pictures, and the Decal features
that put them on its parts.

    .venv/Scripts/python.exe -m examples.walking_excavator.decals

Draws the stickers into ``walking-excavator/decals`` and adds a Decal to
each part that wears one (once; running it again changes nothing).  The
pictures are drawn here rather than copied in, so they can be changed and
the whole set made again.
"""
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from .common import OUT  # noqa: E402

DECALS = OUT / "decals"
PARTS = OUT / "parts"
FONT = r"C:\Windows\Fonts\bahnschrift.ttf"
LOGO = ROOT.parent / "iiteg-brand" / "iiteg-logo-black-transparent.png"
BEAVER = ROOT / "inventcraft" / "ui" / "brand" / "inventcraft-256.png"

YELLOW = (255, 196, 0, 255)
BLACK = (22, 22, 24, 255)
WHITE = (250, 250, 247, 255)
NAVY = (31, 47, 92, 255)


def font(size, weight=700):
    f = ImageFont.truetype(FONT, size)
    try:
        f.set_variation_by_axes([weight, 100])
    except Exception:                                   # noqa: BLE001
        pass
    return f


def _rounded(size, radius, fill, outline=None, width=0):
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius, fill=fill,
                        outline=outline, width=width)
    return im, d


def warning(text, width=900):
    """An ISO style warning: a yellow triangle with a black edge and an
    exclamation mark, the words under it on white."""
    h = int(width * 1.08)
    im, d = _rounded((width, h), 40, WHITE, BLACK, 10)
    tri = int(width * 0.62)
    cx, top = width // 2, int(width * 0.08)
    pts = [(cx, top), (cx + tri // 2, top + int(tri * 0.87)),
           (cx - tri // 2, top + int(tri * 0.87))]
    d.polygon(pts, fill=BLACK)
    inset = 26
    inner = [(cx, top + inset * 2), (cx + tri // 2 - inset * 1.7,
                                     top + int(tri * 0.87) - inset),
             (cx - tri // 2 + inset * 1.7, top + int(tri * 0.87) - inset)]
    d.polygon(inner, fill=YELLOW)
    f = font(int(tri * 0.5), 800)
    d.text((cx, top + int(tri * 0.56)), "!", font=f, fill=BLACK, anchor="mm")
    f2 = font(int(width * 0.105), 700)
    y = top + int(tri * 0.87) + int(width * 0.08)
    for line in text.split("\n"):
        d.text((cx, y), line, font=f2, fill=BLACK, anchor="mt")
        y += int(width * 0.13)
    return im


def stripes(width=1600, height=360, band=110):
    """Black and yellow chevrons, the back of every machine."""
    im = Image.new("RGBA", (width, height), YELLOW)
    d = ImageDraw.Draw(im)
    for x in range(-height, width + height, band * 2):
        d.polygon([(x, height), (x + band, height), (x + band + height, 0),
                   (x + height, 0)], fill=BLACK)
    return im


def logo(width=1600):
    """The IITEG wordmark, black, from the brand folder."""
    src = Image.open(LOGO).convert("RGBA")
    box = src.getchannel("A").getbbox()
    src = src.crop(box)
    h = round(width * src.height / src.width)
    return src.resize((width, h), Image.LANCZOS)


def badge(width=1500):
    """InventCraft on a navy plate, the beaver at the start."""
    h = int(width * 0.27)
    im, d = _rounded((width, h), h // 5, NAVY)
    beaver = Image.open(BEAVER).convert("RGBA").resize((h - 40, h - 40),
                                                         Image.LANCZOS)
    mask = Image.new("L", beaver.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, beaver.width - 1,
                                            beaver.height - 1), 36, fill=255)
    im.paste(beaver, (20, 20), mask)
    f = font(int(h * 0.42), 700)
    d.text((h + 30, h // 2), "InventCraft", font=f, fill=WHITE, anchor="lm")
    return im


def model(text="SPIDER 4", width=1400):
    """The model name, black letters on the yellow, with a gold rule."""
    f = font(int(width * 0.2), 800)
    im = Image.new("RGBA", (width, int(width * 0.3)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.text((0, int(width * 0.13)), text, font=f, fill=BLACK, anchor="lm")
    d.rectangle((0, int(width * 0.25), width - 1, int(width * 0.28)),
                fill=BLACK)
    return im


def livery(width=2000):
    """A picture for the boom: black and orange chevrons running back from
    the beaver in a navy roundel, so it reads as a printed sticker and
    not as lettering cut into the steel."""
    h = int(width * 0.2)
    im = Image.new("RGBA", (width, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    band_top, band_bot = int(h * 0.22), int(h * 0.78)
    d.rectangle((h // 2, band_top, width - 1, band_bot), fill=BLACK)
    step = int(h * 0.42)
    for x in range(h, width + step, step):
        d.polygon([(x, band_top + 8), (x + step // 2, (band_top + band_bot) // 2),
                   (x, band_bot - 8), (x + step // 3, band_bot - 8),
                   (x + step // 2 + step // 3, (band_top + band_bot) // 2),
                   (x + step // 3, band_top + 8)], fill=(232, 112, 42, 255))
    # fade the chevrons out over the last third
    ramp = np.ones(width)
    start = int(width * 0.62)
    ramp[start:] = np.linspace(1.0, 0.0, width - start)
    alpha = np.array(im.getchannel("A"), float) * ramp[None, :]
    im.putalpha(Image.fromarray(alpha.astype(np.uint8)))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, h - 1, h - 1), fill=NAVY, outline=(232, 112, 42, 255),
              width=max(4, h // 40))
    beaver = Image.open(BEAVER).convert("RGBA").resize((int(h * 0.8),) * 2,
                                                         Image.LANCZOS)
    mask = Image.new("L", beaver.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, beaver.width - 1, beaver.height - 1),
                                 fill=255)
    im.paste(beaver, (int(h * 0.1), int(h * 0.1)), mask)
    return im


PICTURES = {
    "livery.png": lambda: livery(),
    "iiteg.png": lambda: logo(),
    "inventcraft.png": lambda: badge(),
    "spider-4.png": lambda: model(),
    "keep-clear.png": lambda: warning("KEEP CLEAR\nOF SWING AREA"),
    "crush-point.png": lambda: warning("CRUSH\nPOINT"),
    "stripes.png": lambda: stripes(),
}

# part, picture, which face (its outward normal in the part), width mm,
# x, y from the face's middle, angle
STICKERS = [
    # along the boom and the dipper, reading the right way up on both sides
    ("Boom 14mm web", "livery.png", (0, 1, 0), 1150, -20, 0, 90),
    ("Boom 14mm web", "livery.png", (0, -1, 0), 1150, -20, 0, 90),
    ("Dipper 12mm web", "spider-4.png", (0, 1, 0), 480, 0, 0, 90),
    ("Dipper 12mm web", "spider-4.png", (0, -1, 0), 480, 0, 0, 90),
    # the back of the machine: stripes, a warning on each corner
    ("Counterweight casting", "stripes.png", (-1, 0, 0), 1000, 0, 0, 270),
    ("Counterweight casting", "keep-clear.png", {"near": [-1314, 836, 339]}, 190, 0, 0, 0),
    ("Counterweight casting", "keep-clear.png", {"near": [-1314, -836, 339]}, 190, 0, 0, 180),
    # the maker's plate on the outer side of the engine hood
    ("Engine hood 3mm bent", "inventcraft.png", {"near": [-414, -990, 372]}, 380, -430, 0, 180),
]


def _axis(normal):
    """(0, -1, 0) as the query wants it: "-y"; a slanted one as it is."""
    if sum(1 for v in normal if v) == 1:
        for v, name in zip(normal, "xyz"):
            if v:
                return ("+" if v > 0 else "-") + name
    return [float(v) for v in normal]


def draw():
    DECALS.mkdir(parents=True, exist_ok=True)
    for name, make in PICTURES.items():
        make().save(DECALS / name)
        print("  drew", name)


def stick():
    from inventcraft.bridge.host import InProcessHost
    host = InProcessHost()
    by_part = {}
    for part, pic, normal, width, x, y, angle in STICKERS:
        by_part.setdefault(part, []).append((pic, normal, width, x, y, angle))
    for part, stickers in by_part.items():
        path = os.path.abspath(PARTS / (part + ".icpart"))
        doc = host.call("open_document", {"path": path})["doc"]
        tree = host.call("model_tree", {"doc": doc})
        had = sum(1 for f in tree["features"] if f.get("type") == "decal")
        if had:
            print("  %s already wears %d" % (part, had))
            host.call("close_document", {"doc": doc})
            continue
        ops = []
        for pic, normal, width, x, y, angle in stickers:
            rel = os.path.relpath(DECALS / pic, PARTS).replace(os.sep, "/")
            ops.append({"op": "decal", "name": "Decal " + pic.split(".")[0],
                        "refs": {"faces": dict(normal, kind="plane")
                                 if isinstance(normal, dict) else
                                 {"kind": "plane", "normal": _axis(normal),
                                  "largest": True}},
                        "image": rel, "width": str(width), "x": str(x),
                        "y": str(y), "angle": str(angle)})
        r = host.call("build", {"doc": doc, "ops": ops})
        if not r.get("ok"):
            raise SystemExit("%s: %s" % (part, r.get("error") or r))
        host.call("save_document", {"doc": doc})
        print("  %s: %d decal(s)" % (part, len(ops)))


if __name__ == "__main__":
    draw()
    if "--draw-only" not in sys.argv:
        stick()
