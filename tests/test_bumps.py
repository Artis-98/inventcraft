"""Bump maps: every appearance's own, adjusted on the model, carried by the
file, and the same in the view as in a render."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

WORK = tempfile.mkdtemp(prefix="ic_bumps_")
os.environ["INVENTCRAFT_SETTINGS_ORG"] = "IITEG-bump-tests"
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")

import numpy as np                                             # noqa: E402
from PySide6 import QtGui, QtWidgets                           # noqa: E402

from inventcraft.core import materials                         # noqa: E402
from inventcraft.core.document import Document                 # noqa: E402
from inventcraft.core.features import PrimitiveFeature         # noqa: E402
from inventcraft.core.materials import Appearance              # noqa: E402
from inventcraft.ui import texturing                           # noqa: E402

FAILS = []
app = QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


# ---- what ships
looks = materials.builtin_appearances()
bare = [a.name for a in looks if not a.bump]
check("nearly every finish has relief", len(bare) < 12, bare)
check("each bump it names is there", all(
    materials.bump_file(a) for a in looks if a.bump),
    [a.name for a in looks if a.bump and not materials.bump_file(a)][:5])
photos = [a for a in looks if a.texture.startswith("ph-")]
measured = [a for a in photos if os.path.basename(os.path.dirname(
    materials.bump_file(a))) == "bumps"]
check("photographs come with their measured heights",
      len(measured) >= len(photos) - 2, (len(measured), len(photos)))
by = {a.name: a for a in looks}
check("paint is orange peel", "orange-peel" in
      by["Paint, Gloss White"].bump_map)
check("a mirror is flat", not by["Chrome"].bump)
check("silk filament is printed, not gold",
      "print-layers" in by["PLA, Silk Gold"].bump_map)

# ---- the tiles
check("the same size and no turn is one tile",
      texturing.lattice(1.0, 0.0) == (1, 1, 0))
check("a quarter turn is found", texturing.lattice(1.0, 90.0) == (1, 0, 1))
wave = np.sin(np.arange(64) / 64 * 2 * np.pi)[None, :] * np.ones((64, 1))
n = texturing.normals(wave, 1.0)
check("a normal map wraps at its edge",
      abs(int(n[0, 0, 0]) - int(n[0, -1, 0])) < 12)
check("no height, no lean", (texturing.normals(np.ones((8, 8)), 1.0)
                             [:, :, 2] > 250).all())
adjusted = Appearance("Trial", texture="ph-brick_4.jpg", texture_scale=40,
                      texture_rotation=30, bump=0.5, bump_scale=9,
                      bump_map="bumps/rubber.png", bump_rotation=20)
pair = texturing.tiles(adjusted)
check("a picture and another bump make a matching pair",
      pair and os.path.isfile(pair[0]) and os.path.isfile(pair[1])
      and pair[2] % 40 == 0, pair)
check("all of it is kept in the file",
      Appearance.from_dict(adjusted.to_dict()) == adjusted)

# ---- carried by a file
library = materials.library()
changed = Appearance.from_dict({**library.appearance(
    "Brass").to_dict(), "bump": 0.77})
library.put_appearance(changed)
check("adjusted is known", library.is_adjusted("Brass"))
doc = Document()
doc.appearance = "Brass"
box = PrimitiveFeature()
box.kind, box.a, box.b, box.c, box.operation = "box", "60", "40", "20", "new"
doc.add_feature(box)
doc.rebuild()
data = doc.to_dict()
library.reset_appearance("Brass")
check("reset", not library.is_adjusted("Brass"))
other = Document()
other.appearance = "Brass"
other.own_looks = data["looks"]
check("a file brings its own look along",
      other.material_appearance.bump == 0.77)
check("and passes it on", "Brass" in other.to_dict().get("looks", {}))
check("what is as it ships is not written",
      "looks" not in Document().to_dict())

# ---- on the model
from inventcraft.ui.main_window import MainWindow              # noqa: E402

win = MainWindow()
win.resize(1100, 760)
win.show()


def pump(n=12):
    for _ in range(n):
        app.processEvents()


def grain(path):
    """How uneven the middle of a picture is, pixel to pixel."""
    image = QtGui.QImage(path).convertToFormat(QtGui.QImage.Format_RGB888)
    w, h = image.width(), image.height()
    raw = np.frombuffer(image.constBits(), np.uint8).reshape(
        h, image.bytesPerLine())[:, :w * 3].reshape(h, w, 3).astype(float)
    mid = raw[int(h * .45):int(h * .55), int(w * .45):int(w * .55)]
    return float(np.abs(np.diff(mid.mean(axis=2), axis=1)).mean())


pump()
win.new_document()
pump()
f = PrimitiveFeature()
f.kind, f.a, f.b, f.c, f.operation = "box", "80", "60", "30", "new"
win.document.add_feature(f)
win.document.appearance = "Rubber, Black"
win.document.rebuild()
win.rebuild()
pump()
view = win.viewport
view.set_view("front")
view.fit_all()
pump()
check("one object for the body, not one a face",
      len(view._textures["model"]) == 1, view._textures)


def shot(name, **how):
    path = os.path.join(WORK, name + ".png")
    if how.pop("render", False):
        view.render_image(path, 700, 500, **how)
    else:
        view.grab_image(path, True)
    return grain(path)


def with_bump(amount):
    look = Appearance.from_dict({**win.document.material_appearance.to_dict(),
                                 "colour": "#a0a0a0", "bump": amount,
                                 "bump_scale": 40.0})
    view.preview_appearance("Rubber, Black", look)
    pump(4)


with_bump(0.0)
flat = shot("flat"), shot("flat_r", render=True)
with_bump(1.0)
deep = shot("deep"), shot("deep_r", render=True)
check("relief shows in the view", deep[0] > flat[0] + 0.5, (flat, deep))
check("and in the first render", deep[1] > flat[1] + 0.5, (flat, deep))
check("a render can be made flat",
      shot("off", render=True, bump=1e-9) < deep[1] / 2)
check("and leaves the view as it was", shot("again") > flat[0] + 0.5)

win.adjust_appearance()
dialog = win._adjusting
dialog.bump_amount.setValue(-60)
dialog.texture_rotation.setValue(25)
check("Adjust shows what it was given",
      dialog.harvest_appearance().bump == -0.6
      and dialog.harvest_appearance().texture_rotation == 25)
dialog.reject()
pump()
check("Cancel puts it back", not materials.library().is_adjusted(
    "Rubber, Black"))
win.adjust_appearance()
win._adjusting.bump_amount.setValue(80)
win._adjusting.accept()
pump()
check("OK keeps it", materials.library().appearance(
    "Rubber, Black").bump == 0.8)
win.adjust_appearance()
win._adjusting.reset_button.click()
win._adjusting.accept()
pump()
check("Reset has it as it came",
      not materials.library().is_adjusted("Rubber, Black"))
win.document.modified = False

print()
print("FAILED: %s" % FAILS if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
