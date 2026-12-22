"""Fetch the height map that goes with each photographic texture.

    .venv/Scripts/python.exe tools/take_bumps.py [name ...]

Poly Haven and ambientCG measure the relief of what they photograph and
release it with the picture, all CC0.  The one belonging to every texture
in CREDITS.md is fetched, made 512 pixels and grey, its heights stretched
to the whole range, and kept under the texture's own name in
assets/textures/bumps, where materials.bump_file looks first.
"""
import concurrent.futures
import io
import json
import os
import re
import sys
import urllib.request
import zipfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
TEXTURES = os.path.join(os.path.dirname(HERE), "inventcraft", "ui", "assets",
                        "textures")
OUT = os.path.join(TEXTURES, "bumps")
N = 512


def get(url):
    request = urllib.request.Request(url, headers={
        "User-Agent": "texture-fetch/1.0"})
    with urllib.request.urlopen(request, timeout=90) as answer:
        return answer.read()


def polyhaven(name):
    files = json.loads(get("https://api.polyhaven.com/files/" + name))
    maps = files.get("Displacement") or files.get("Bump")
    if not maps:
        raise LookupError("no height map")
    size = maps.get("1k") or maps[sorted(maps)[0]]
    return get((size.get("jpg") or size["png"])["url"])


def ambientcg(name):
    pack = zipfile.ZipFile(io.BytesIO(get(
        "https://ambientcg.com/get?file=%s_1K-JPG.zip" % name)))
    for member in pack.namelist():
        if "displacement" in member.lower():
            return pack.read(member)
    raise LookupError("no height map")


def shrink(raw):
    image = Image.open(io.BytesIO(raw))
    v = np.asarray(image, float)
    if v.ndim == 3:
        v = v[..., :3].mean(axis=2)
    low, high = np.percentile(v, (0.3, 99.7))
    v = ((v - low) / max(high - low, 1e-6)).clip(0, 1)
    return Image.fromarray((v * 255).round().astype(np.uint8)).resize(
        (N, N), Image.LANCZOS)


def one(job):
    file, source, name = job
    path = os.path.join(OUT, file)
    if os.path.isfile(path):
        return file, "kept"
    try:
        raw = polyhaven(name) if source == "ph" else ambientcg(name)
        shrink(raw).save(path, quality=58, optimize=True)
        return file, "ok"
    except Exception as why:                            # noqa: BLE001
        return file, "FAILED %s: %s" % (type(why).__name__, why)


def main():
    os.makedirs(OUT, exist_ok=True)
    text = open(os.path.join(TEXTURES, "CREDITS.md"), encoding="utf-8").read()
    jobs = [(f, "ph", n) for f, n in re.findall(
        r"\| (\S+) \| [^|]*polyhaven\.com/a/([\w-]+)\)", text)]
    jobs += [(f, "acg", n) for f, n in re.findall(
        r"\| (\S+) \| [^|]*ambientcg\.com/view\?id=(\w+)\)", text)]
    if sys.argv[1:]:
        jobs = [j for j in jobs if j[0] in sys.argv[1:] or j[2] in sys.argv[1:]]
    counts = {}
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        for file, how in pool.map(one, jobs):
            counts[how.split()[0]] = counts.get(how.split()[0], 0) + 1
            if how.startswith("FAILED"):
                print("  ", file, how, flush=True)
    print(len(jobs), counts)


if __name__ == "__main__":
    main()
