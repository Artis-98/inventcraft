"""Decals are in the pictures of an animation, and go with their part.

studio frames and film drew the parts without the pictures on them, which
render_view does show.
"""
import base64
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []


def check(name, ok, note=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name,
                         "" if ok else "  -- %s" % (note,)))
    if not ok:
        FAILS.append(name)


host = InProcessHost()


from PIL import Image                                        # noqa: E402

folder = tempfile.mkdtemp()
sticker = os.path.join(folder, "sticker.png")
Image.new("RGB", (100, 100), (255, 0, 0)).save(sticker)
part = host.call("new_document", {})["doc"]
host.call("build", {"doc": part, "ops": [
    {"op": "primitive", "kind": "box", "a": 60, "b": 60, "c": 10},
    {"op": "decal", "refs": {"faces": {"normal": "+z", "largest": True}},
     "image": sticker, "width": "40"}]})
file = os.path.join(folder, "Base Plate.icpart")
host.call("save_document", {"doc": part, "path": file})
asm = host.call("new_document", {"type": "assembly"})["doc"]
host.call("place_component", {"doc": asm, "file": file, "grounded": True})
host.call("place_component", {"doc": asm, "file": file, "name": "Mover",
                              "transform": {"position": [100, 0, 0]}})


def red(data):
    """How many red points, and the middle of them across."""
    im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
    w, h = im.size
    px = im.load()
    at = [x for x in range(w) for y in range(h)
          if px[x, y][0] > 120 and px[x, y][1] < 70 and px[x, y][2] < 70]
    return len(at), sum(at) / len(at) if at else 0


r = host.call("studio", {"doc": asm, "action": "set", "name": "Away",
                         "steps": [
    {"kind": "component", "components": "Mover:1", "start": 0, "end": 1,
     "direction": "+X", "to": 60}]})
r = host.call("studio", {"doc": asm, "action": "frames", "name": "Away",
                         "at": [0, 1], "view": "top"})
frames = [red(f["png_base64"]) for f in r["pictures"]]
print(frames)
check("the decals are in the first picture", frames[0][0] > 500, frames)
check("in the last too", frames[1][0] > 500, frames)
check("and one has gone along with its part",
      frames[1][1] - frames[0][1] > 20, frames)

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
