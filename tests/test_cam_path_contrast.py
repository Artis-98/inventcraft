"""The toolpath and the saw cuts can be seen on a sheet in every scheme, and changes with it."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                     # noqa: E402

from inventcraft.core.cam import CamDocument                      # noqa: E402
from inventcraft.core.document import Document                    # noqa: E402
from inventcraft.core.features import (                           # noqa: E402
    ExtrudeFeature, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch       # noqa: E402
from inventcraft.ui import theme                                  # noqa: E402
from inventcraft.ui.main_window import MainWindow                 # noqa: E402
from inventcraft.ui.theme import C                                # noqa: E402

SHEET, PART = "#4a525b", "#7f8894"


# the 3D view takes a colour's numbers as linear light
def linear(colour):
    if isinstance(colour, str):
        return tuple(int(colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    return tuple(colour[:3])


def light(colour):
    r, g, b = linear(colour)
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    low, high = sorted((light(a), light(b)))
    return (high + .05) / (low + .05)


def lab(colour):
    def f(t):
        return t ** (1 / 3) if t > .008856 else 7.787 * t + 16 / 116
    r, g, b = linear(colour)
    x = f((.4124 * r + .3576 * g + .1805 * b) / .9505)
    y = f(light(colour))
    z = f((.0193 * r + .1192 * g + .9505 * b) / 1.089)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def apart(a, b):
    return sum((p - q) ** 2 for p, q in zip(lab(a), lab(b))) ** .5


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
folder = tempfile.mkdtemp()
doc = Document()
drawn = SketchFeature()
drawn.sketch = Sketch(STANDARD_PLANES["XY"], "Outline")
drawn.sketch.add_rectangle((0, 0), (80, 50))
doc.add_feature(drawn)
doc.add_feature(ExtrudeFeature(distance="3", sketch_id=drawn.id))
doc.rebuild()
part = doc.save(os.path.join(folder, "Plate.icpart"))
cam = CamDocument()
cam.add_part(part)
cam.lead_length = "3"
cam.rebuild(folder)
cam.auto_arrange()
cam.rebuild(folder)
assert not cam.last_report.toolpath.errors
sheet = cam.save(os.path.join(folder, "Sheet.iccam"))

win = MainWindow()
win.show()
assert win.open_path(sheet)
app.processEvents()
# a straight cut, edge to edge, as a nest leaves them
win.cam.sheets[win.cam.current].cuts = [(0.0, 100.0, 1500.0, 100.0)]
view, put = win.viewport, win.viewport.draw_shape
used = []


def draw_shape(shape, colour, width=1.8, **more):
    used.append((colour, width))
    return put(shape, colour, width, **more)


view.draw_shape = draw_shape
paths = {}
for name in theme.THEMES:
    # the scheme changes while the sheet is open
    theme.set_theme(name)
    used.clear()
    win._preferences_applied()
    app.processEvents()
    path = {c for c, w in used if w == 2.2}
    lead = {c for c, w in used if w == 2.0}
    saw = {c for c, w in used if w == 1.4}
    assert len(path) == len(lead) == len(saw) == 1, (name, used)
    path, lead, saw = path.pop(), lead.pop(), saw.pop()
    paths[name] = path
    if theme.is_dark():
        assert (path, lead, saw) == ("#ffb648", "#69c26b", "#4da3d9"), name
        continue
    for line in (path, lead, saw):
        for back in (C.bg_top, C.bg_bottom):
            assert contrast(line, back) >= 3, (
                name, line, round(contrast(line, back), 2))
        for other in (C.highlight, C.preselect, C.error, SHEET, PART):
            assert apart(line, other) >= 20, (name, line, other)
    assert min(apart(path, lead), apart(path, saw), apart(lead, saw)) >= 20
    print("PASS", name, flush=True)
assert len(set(paths.values())) == 2
print("PASS the lines follow the scheme on an open sheet", flush=True)
os._exit(0)
