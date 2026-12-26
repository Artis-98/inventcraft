"""Labels in the window: their own colours whatever the paint is under
them, soft edges that stay soft, and going along when their part moves.  And a
part inside a sub-assembly, which looks as it does placed on its own."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_decalview_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

import numpy as np  # noqa: E402
from OCP.gp import gp_Trsf, gp_Vec  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.theme import stylesheet  # noqa: E402

FAILS = []
OUT = sys.argv[1] if len(sys.argv) > 1 else WORK


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if str(extra) and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


# left half white paper; right half clear, with a soft white disc
im = Image.new("RGBA", (400, 200), (0, 0, 0, 0))
im.paste((255, 255, 255, 255), (0, 0, 200, 200))
mask = Image.new("L", (400, 200), 0)
ImageDraw.Draw(mask).ellipse((240, 40, 360, 160), fill=255)
mask = mask.filter(ImageFilter.GaussianBlur(12))
soft = np.zeros((200, 400, 4), np.uint8)
soft[..., 3] = np.asarray(mask)
soft[..., :3] = np.where(soft[..., 3:] > 0, 255, 0)
soft[:, :210] = np.asarray(im)[:, :210]
sticker = os.path.join(WORK, "soft.png")
Image.fromarray(soft, "RGBA").save(sticker)
h = InProcessHost()
d = h.call("new_document", {})["doc"]
r = h.call("build", {"doc": d, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"rect": {"center": [0, 0], "size": [240, 120]}}]},
    {"op": "extrude", "name": "Block", "sketch": "$s", "distance": 10},
    {"op": "decal", "refs": ["Block.end"], "image": sticker, "width": 200},
    {"op": "properties", "appearance": "#f2b20a"}]})
part = os.path.join(WORK, "Block.icpart")
h.call("save_document", {"doc": d, "path": part})
a = h.call("new_document", {"type": "assembly"})["doc"]
h.call("place_component", {"doc": a, "file": part, "name": "B",
                           "grounded": True})
asm = os.path.join(WORK, "One.icasm")
h.call("save_document", {"doc": a, "path": asm})
d = h.call("new_document", {})["doc"]
h.call("build", {"doc": d, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"rect": {"center": [0, 0], "size": [50, 50]}}]},
    {"op": "extrude", "name": "Cube", "sketch": "$s", "distance": 50},
    {"op": "properties", "appearance": "#6b4a2f"}]})
cube = os.path.join(WORK, "Cube.icpart")
h.call("save_document", {"doc": d, "path": cube})
a = h.call("new_document", {"type": "assembly"})["doc"]
h.call("place_component", {"doc": a, "file": cube, "grounded": True})
inner = os.path.join(WORK, "Inner.icasm")
h.call("save_document", {"doc": a, "path": inner})
a = h.call("new_document", {"type": "assembly"})["doc"]
h.call("place_component", {"doc": a, "file": cube, "grounded": True})
h.call("place_component", {"doc": a, "file": inner, "grounded": True,
                           "transform": {"position": [100, 0, 0]}})
two = os.path.join(WORK, "Two.icasm")
h.call("save_document", {"doc": a, "path": two})

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle(ms=700):
    t = QtCore.QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


def shot(name):
    settle(300)
    path = os.path.join(OUT, name + ".png")
    win.viewport.grab_image(path)
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


def white(pic):
    """The paper: whiter than the backdrop, clear of the buttons."""
    return np.argwhere(pic[:, :600].min(axis=2) > 253)


for kind, path in (("part", part), ("assembly", asm)):
    print("in " + kind)
    win.open_path(path)
    settle(1500)
    vp = win.viewport
    vp.set_view("top") if hasattr(vp, "set_view") else vp.view_top()
    vp.fit_all() if hasattr(vp, "fit_all") else vp.fit()
    settle(800)
    pic = shot(kind)
    at = white(pic)
    check("the paper is white, not the paint's yellow", len(at) > 3000,
          len(at))
    if not len(at):
        continue
    # the disc, clear of the paper on its left
    top, low = at[:, 0].min(), at[:, 0].max()
    left = at[:, 1].max() + 20
    # and of the navigation bar at the right
    disc = pic[top:low, left:left + 240]
    check("soft edges are never darker than the paint",
          (disc.max(axis=2) < 150).mean() < 0.0005 and (
              disc.min(axis=2) > 245).sum() > 3000,
          (disc.max(axis=2) < 150).mean())
with win.viewport.stage() as shoot:
    path = os.path.join(OUT, "traced.png")
    done = shoot(path, 500, 300)
pic = np.asarray(Image.open(path).convert("RGB")).astype(int) if done \
    else np.zeros((300, 500, 3), int)
if pic[30, 250][0] > 200 and pic[30, 250][2] < 90:
    print("ray traced")
    check("the paper is white", pic[150, 140].min() > 230, pic[150, 140])
    check("the paint shows through what is clear", np.abs(
        pic[60, 270] - pic[30, 250]).max() < 12, pic[60, 270])
moved = gp_Trsf()
moved.SetTranslation(gp_Vec(0, 60, 0))
occ = next(iter(win.viewport._component_ais))
was = white(shot("before")).mean(axis=0)
win.viewport.move_component(occ, moved)
now = white(shot("after"))
check("a label goes along with its part", len(now) > 3000
      and was[0] - now.mean(axis=0)[0] > 40, (was, len(now) and now.mean(
          axis=0)))
win.open_path(two)
settle(1500)
win.viewport.set_view("top")
win.viewport.fit_all()
settle(500)
pic = shot("nested")
mid = pic.shape[0] // 2
alone, nested = (pic[mid, int(pic.shape[1] * f)] for f in (0.25, 0.75))
check("a part in a sub-assembly looks as it does on its own",
      np.abs(alone - nested).max() <= 2 and alone[0] > alone[2] + 20,
      (alone, nested))
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
