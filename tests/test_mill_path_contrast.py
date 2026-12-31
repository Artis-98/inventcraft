"""The milling path can be seen in every scheme, and changes with it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                     # noqa: E402

from inventcraft.core.features import (                           # noqa: E402
    ExtrudeFeature, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch       # noqa: E402
from inventcraft.ui import theme                                  # noqa: E402
from inventcraft.ui.main_window import MainWindow                 # noqa: E402
from inventcraft.ui.theme import C                                # noqa: E402


# the 3D view takes a colour's numbers as linear light
def light(colour):
    r, g, b = ([int(colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
               if isinstance(colour, str) else colour[:3])
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    low, high = sorted((light(a), light(b)))
    return (high + .05) / (low + .05)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
drawn = SketchFeature()
drawn.sketch = Sketch(STANDARD_PLANES["XY"], "Outline")
drawn.sketch.add_rectangle((0, 0), (40, 30))
win.document.add_feature(drawn)
win.document.add_feature(ExtrudeFeature(distance="8", sketch_id=drawn.id))
win.document.rebuild()
app.processEvents()
win.show_milling()
mill = win._mill_dock.widget()
if not mill.setup().operations:
    mill.add_op("roughing")
mill.generate()
harness_wait = 0
while not mill.results and harness_wait < 600:
    app.processEvents()
    app.thread().msleep(50)
    harness_wait += 1
assert mill.results, "no milling path was made"

view, put = win.viewport, win.viewport.draw_shape
used = []


def draw_shape(shape, colour, width=1.8, **more):
    used.append((colour, bool(more.get("dashed"))))
    return put(shape, colour, width, **more)


view.draw_shape = draw_shape
seen = {}
bad = []
for name in theme.THEMES:
    # the scheme changes while the window is open
    theme.set_theme(name)
    used.clear()
    win._preferences_applied()
    app.processEvents()
    feed = {c for c, dashed in used if not dashed}
    rapid = {c for c, dashed in used if dashed}
    if len(feed) != 1 or len(rapid) != 1:
        bad.append((name, "not drawn again", used[:]))
        continue
    feed, rapid = feed.pop(), rapid.pop()
    seen[name] = (feed, rapid)
    if theme.is_dark():
        if (feed, rapid) != ("#c88a12", "#d0453a"):
            bad.append((name, "a dark scheme changed", feed, rapid))
        continue
    for line in (feed, rapid):
        for back in (C.bg_top, C.bg_bottom):
            if contrast(line, back) < 3:
                bad.append((name, line, round(contrast(line, back), 2)))
for line in bad:
    print("FAIL", line, flush=True)
if not bad:
    print("PASS the milling path shows in every scheme", flush=True)
os._exit(1 if bad else 0)
