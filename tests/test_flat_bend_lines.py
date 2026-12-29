"""The Flat Pattern in the view with its bend lines: a centre line for each
bend, up told from down by the kind of line, never picked, gone with the
flat; and the DXF, whose bend lines are never on the layer that is cut."""

import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from OCP.Aspect import Aspect_TypeOfLine                           # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox                   # noqa: E402

from inventcraft.core import fileio, kernel, materials  # noqa: E402
from inventcraft.core import sheetmetal as sm                            # noqa: E402
from inventcraft.core.features import ImportFeature                      # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402
from inventcraft.ui.theme import stylesheet                              # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_bend_lines_")
SHOTS = os.environ.get("INVENTCRAFT_SHOTS", "")
T = 2.0


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def edge_where(shape, test):
    for e in kernel.explore(shape, kernel.TopAbs_EDGE):
        if sm._is_line(e) and all(test(p) for p in sm._edge_ends(e)):
            return e
    return None


app = QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1400, 900)
win.show()
app.processEvents()


def settle(ms=400):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def drawn():
    """{kind of line: the (start, end) of each edge drawn in it}"""
    out = {}
    for ais in getattr(win.viewport, "bend_lines", ()):
        kind = ais.Attributes().WireAspect().Aspect().Type()
        out.setdefault(kind, []).extend(
            sm._edge_ends(e)
            for e in kernel.explore(ais.Shape(), kernel.TopAbs_EDGE))
    return out


def bends(way):
    """The same, as the flat pattern has them, on its front and back."""
    flat = sm.flat_pattern(win.document)
    return [((*a, z), (*b, z))
            for (a, b, _angle), info in zip(flat.bends, flat.bend_info)
            if (info["toward"] == "front") == (way == "up")
            for z in (0.0, -T)]


def same(some, others):
    left = list(others)
    for a, b in some:
        hit = next((o for o in left if min(
            max(math.dist(a, o[0]), math.dist(b, o[1])),
            max(math.dist(a, o[1]), math.dist(b, o[0]))) < 1e-6), None)
        if hit is None:
            return False
        left.remove(hit)
    return not left


print("a sheet with one wall up and one down")
plate = BRepPrimAPI_MakeBox(100, 60, T).Shape()
body = sm.flange(plate, edge_where(plate, lambda p: abs(p[2] - T) < 1e-9
                                   and abs(p[1]) < 1e-9), T, 2.0, 90, 30)
body = sm.flange(body, edge_where(body, lambda p: abs(p[2]) < 1e-9
                                  and abs(p[1] - 60) < 1e-9), T, 2.0, 90, 30)
box = kernel.bounding_box(body)
check("one each way", box[2] < -20 and box[5] > 20, box)
step = os.path.join(WORK, "zed.stp")
fileio.write_step(body, step)
win.new_document(prompt=False)
feature = ImportFeature()
feature.path = step
win.document.add_feature(feature)
win.rebuild()
top = max((f for f in kernel.faces(win.document.shape)
           if sm._kind(f) == sm.GeomAbs_Plane
           and abs(kernel.bounding_box(f)[2] - T) < 1e-4
           and abs(kernel.bounding_box(f)[5] - T) < 1e-4),
          key=kernel.face_area)
sm.convert(win.document, thickness="2", base_face=top)
win.rebuild()
win._sync_sheet_tab(show=True)
app.processEvents()
check("no bend lines on the folded part", not drawn())

print("laid flat")
check("it lays flat", win.enter_flat())
settle()
UP, DOWN = Aspect_TypeOfLine.Aspect_TOL_DOTDASH, \
    Aspect_TypeOfLine.Aspect_TOL_DASH
got = drawn()
check("the bend up in a chain line, on its place",
      len(bends("up")) == 2 and same(got.get(UP, []), bends("up")), got)
check("the bend down in a dashed one",
      len(bends("down")) == 2 and same(got.get(DOWN, []), bends("down")), got)
check("the message says which is which",
      "1 bend(s) up (chain lines), 1 down (dashed lines)"
      in win.status_message.text(), win.status_message.text())
if SHOTS:
    win.viewport.grab_image(os.path.join(SHOTS, "bend_lines.png"))

print("only to be looked at")
vp = win.viewport
where = got[UP][0] if got.get(UP) else bends("up")[0]
x, y = vp.project([(a + b) / 2.0 for a, b in zip(*where)])
vp._detect(x, y)
found = vp.context.DetectedInteractive() if vp.context.HasDetected() else None
check("under the pointer on a line is the sheet",
      found is not None and any(found.Shape().IsSame(a.Shape())
                                for a in vp._model_pieces()), found)
check("the body on screen is the flat alone",
      len(kernel.explore(vp._model_shape, kernel.TopAbs_SOLID)) == 1)

print("they follow an edit")
before = got
win.document.params.set_expression("Thickness", "2")
win.document.sheet_metal.k_factor = "0.3"
win.rebuild()
app.processEvents()
got = drawn()
check("another K-factor, and they have moved with the bends",
      bool(got) and got != before and same(got.get(UP, []), bends("up"))
      and same(got.get(DOWN, []), bends("down")), (before, got))

print("the DXF")


def on_layer(path):
    """{layer: [entity's kind and its numbers]} of the entities."""
    text = open(path, encoding="utf-8", errors="replace").read().splitlines()
    pairs = [(text[i].strip(), text[i + 1].strip())
             for i in range(0, len(text) - 1, 2)]
    start = pairs.index(("2", "ENTITIES"))
    out, now = {}, None
    for code, value in pairs[start + 1:]:
        if code == "0":
            now = [value, {}]
            if value == "ENDSEC":
                break
        elif code == "8":
            out.setdefault(value, []).append(now)
        elif now is not None:
            now[1][code] = value
    return out


def line_of(entity):
    d = entity[1]
    return ((float(d["10"]), float(d["20"])), (float(d["11"]),
                                               float(d["21"])))


flat = sm.flat_pattern(win.document)
x0, y0, _x1, _y1 = flat.box()
wanted = [((a[0] - x0, a[1] - y0), (b[0] - x0, b[1] - y0))
          for a, b, _angle in flat.bends]
layers = on_layer(sm.flat_to_dxf(flat, os.path.join(WORK, "zed.dxf")))
check("the bend lines on their own layer",
      same([line_of(e) for e in layers.get("BEND_CENTERLINE", [])], wanted),
      layers)
cut = [line_of(e) for e in layers.get("OUTER_PROFILE", []) if e[0] == "LINE"]
check("only the outline on the layer that is cut",
      set(layers) == {"OUTER_PROFILE", "BEND_CENTERLINE"} and len(cut) >= 4
      and not any(same([line], [bend]) for line in cut for bend in wanted),
      layers)
layers = on_layer(sm.flat_to_dxf(flat, os.path.join(WORK, "cut.dxf"),
                                 bend_lines=False))
check("and without them nothing but the outline",
      set(layers) == {"OUTER_PROFILE"}, set(layers))

print("another look while it is flat")


def lies_flat():
    box = kernel.bounding_box(win.viewport._model_shape)
    return box[5] - box[2] < T + 0.01 and len(drawn()) == 2


check("flat to begin with", lies_flat())
win.set_material(next(n for n in materials.library().materials
                      if n != win.document.material))
app.processEvents()
check("another material, and it is still the flat", lies_flat())
win.redisplay_body_colours()
app.processEvents()
check("a body's colour likewise", lies_flat())
win.set_separate_colours("")
app.processEvents()
check("and Display Separate Colors", lies_flat())

print("a Bend Perforation edited")
from inventcraft.ui.sheetmetal_ui import BendPerforationDialog  # noqa: E402
saved = win.document.sheet_metal.flat_features


def slots(solid):
    """The openings cut through the sheet."""
    top = max((f for f in kernel.faces(solid)
               if sm._kind(f) == sm.GeomAbs_Plane), key=kernel.face_area)
    return len(kernel.explore(top, sm.TopAbs_WIRE)) - 1


one = sm.FlatFeature(name="One", bends="1", style="straight")
two = sm.FlatFeature(name="Two", bends="2", style="straight")
saved.extend([one, two])
win.rebuild()
app.processEvents()
whole = slots(win.viewport._model_shape)
seen = []


def edited(dialog):
    dialog.fields["slot"].setText("40")
    dialog.fields["width"].setText("0.5")
    app.processEvents()
    seen.append((slots(win.viewport._model_shape), dialog.message.text(),
                 kernel.volume(win.viewport._model_shape)))
    return QtWidgets.QDialog.Accepted


exec_before = BendPerforationDialog.exec
BendPerforationDialog.exec = edited
win.edit_flat_feature(0)
app.processEvents()
after = slots(win.viewport._model_shape)
left = kernel.volume(win.viewport._model_shape)
check("longer slots are fewer", 0 < after < whole, (whole, after))
check("the preview is what comes of it, not the old slots besides",
      seen[0][0] == after and abs(seen[0][2] - left) < 1e-3,
      (seen, after, left))
alone = [f for f in saved if f.name == "Two"]
saved.remove(alone[0])
only = slots(sm.flat_pattern(win.document).solid)
saved.append(alone[0])
check("and it counts its own slots",
      seen[0][1].startswith("%d slot(s) down 1 bend" % only), (seen, only))
BendPerforationDialog.exec = exec_before
del saved[:]
win.rebuild()
app.processEvents()

print("away with the flat")
win.exit_flat()
app.processEvents()
check("the folded part has none", not win.flat_mode and not drawn())
win.enter_flat()
app.processEvents()
check("back with the flat", len(drawn()) == 2)
win.viewport.set_shape(win.document.shown_shape())
check("and never left on another body", not drawn())
win.new_document(prompt=False)
app.processEvents()
check("nor in another file", not drawn())

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
