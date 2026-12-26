"""A sketch dimension as Inventor draws it: a line with an arrow at each
end, solid witness lines, and the value in a break in the line, clear of it
all round; the same size on screen at any zoom.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.ui import dimlines                                 # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-6):
    return math.dist(a, b) <= tol


def crosses(laid, text):
    """Does any stroke run through the value's own box?"""
    for stroke in laid.strokes:
        for a, b in zip(stroke, stroke[1:]):
            for i in range(41):
                x = a[0] + (b[0] - a[0]) * i / 40 - laid.text[0]
                y = a[1] + (b[1] - a[1]) * i / 40 - laid.text[1]
                if abs(x) < text.half_width and abs(y) < text.half_height:
                    return True
    return False


def heads(laid):
    """The arrows, as (point, which way it points)."""
    out = []
    for s in laid.strokes:
        if len(s) == 4 and s[0] == s[3]:
            back = ((s[1][0] + s[2][0]) / 2, (s[1][1] + s[2][1]) / 2)
            d = math.dist(s[0], back)
            out.append((s[0], ((s[0][0] - back[0]) / d,
                               (s[0][1] - back[1]) / d)))
    return out


print("the layout, a pixel to the millimetre")
box = dimlines.Text(12.0, 7.0, (1.0, 0.0), (0.0, 1.0))
L = dimlines.linear((0, 0), (200, 0), (0, 40), (200, 40), (100, 40), box, 1.0)
check("the value is in the middle of the line", near(L.text, (100, 40)))
check("an arrow at each end, pointing out at what it measures",
      sorted(heads(L)) == [((0, 40), (-1.0, 0.0)), ((200, 40), (1.0, 0.0))],
      heads(L))
check("nothing runs through the value", not crosses(L, box))
check("the witness lines start on the geometry and run past the arrows",
      any(near(s[0], (0, 0)) and near(s[1], (0, 47)) for s in L.strokes),
      L.strokes)
L = dimlines.linear((0, 0), (10, 0), (0, 40), (10, 40), (5, 40), box, 1.0)
check("too short for them, the arrows point in from outside",
      sorted(heads(L)) == [((0, 40), (1.0, 0.0)), ((10, 40), (-1.0, 0.0))],
      heads(L))
check("  and the value goes out past them", L.text[0] - 12 > 10 + 12
      and L.text[1] == 40 and not crosses(L, box), L.text)
L = dimlines.linear((0, 0), (40, 0), (0, 40), (40, 40), (20, 40), box, 1.0)
check("room for the arrows only: they stay, the value over the line",
      near(L.text, (20, 40)) and not crosses(L, box)
      and sum(near(s[0], (40, 40)) or near(s[-1], (40, 40))
              for s in L.strokes) == 3
      and max(p[0] for s in L.strokes for p in s) == 40, L)
L = dimlines.linear((0, 0), (26, 0), (0, 40), (26, 40), (13, 40), box, 1.0)
check("  over the arrows too, when they just fit",
      near(L.text, (13, 40)) and not crosses(L, box)
      and not any(s[0][0] < -1 or s[-1][0] > 27 for s in L.strokes), L)
L = dimlines.linear((0, 0), (20, 0), (0, 40), (20, 40), (10, 40), box, 1.0)
check("  and with no room for them they come in from outside, round it",
      near(L.text, (10, 40))
      and not crosses(dimlines.Layout(L.strokes[2:], L.text), box)
      and min(p[0] for s in L.strokes for p in s) == -47
      and max(p[0] for s in L.strokes for p in s) == 67, L)
turned = dimlines.Text(12.0, 7.0, (0.0, 1.0), (-1.0, 0.0))
check("a view rolled a quarter turn breaks the line by the text's height",
      abs(turned.reach((1.0, 0.0)) - 8.0) < 1e-9, turned.reach((1.0, 0.0)))

L = dimlines.radial((0, 0), 50, (30, 0), box, 1.0, across=True)
check("a diameter with its value inside goes right across",
      sorted(h[0] for h in heads(L)) == [(-50, 0), (50, 0)]
      and not crosses(L, box), heads(L))
L = dimlines.radial((0, 0), 50, (120, 0), box, 1.0, across=True)
check("with it outside it still does, an arrow at each side",
      sorted(heads(L)) == [((-50, 0), (-1.0, 0.0)), ((50, 0), (1.0, 0.0))]
      and near(L.text, (120, 0)) and not crosses(L, box), (heads(L), L.text))
for spot in ((90, 60), (-90, 60), (-80, -70), (100, -30)):
    L = dimlines.radial((0, 0), 50, spot, box, 1.0, across=True)
    far, turn, end = L.strokes[0]
    check("placed at %d, %d: across, out, then level to the value" % spot,
          near(L.text, spot) and not crosses(L, box)
          and abs(turn[1] - spot[1]) < 1e-9 and abs(end[1] - spot[1]) < 1e-9
          and abs(math.hypot(*far) - 50) < 1e-9
          and abs(far[0] * turn[1] - far[1] * turn[0]) < 1e-6
          and abs(turn[0]) < abs(end[0]) < abs(spot[0]), L)
for spot in ((55, 0), (52, 20), (-56, -8)):
    L = dimlines.radial((0, 0), 50, spot, box, 1.0, across=True)
    check("too near at %d, %d, the value moves out past the rim" % spot,
          len(heads(L)) == 2 and abs(L.text[0]) > 50 + 12
          and L.text[0] * spot[0] > 0 and not crosses(L, box), L)
L = dimlines.radial((0, 0), 2, (20, 5), box, 1.0, across=True)
check("a circle smaller than its value has it on the side it was put",
      sorted(h[1][0] > 0 for h in heads(L)) == [False, True]
      and all(math.dist(h[0], (0, 0)) < 2.001
              and h[0][0] * h[1][0] + h[0][1] * h[1][1] < 0 for h in heads(L))
      and L.text[0] > 20 and not crosses(L, box), L)
L = dimlines.radial((0, 0), 50, (25, 0), box, 1.0, across=False)
check("a radius with its value inside runs from the centre",
      heads(L) == [((50, 0), (1.0, 0.0))], heads(L))
L = dimlines.radial((0, 0), 50, (120, 60), box, 1.0, across=False)
near_rim, turn, end = L.strokes[0]
check("with it outside, one arrow comes in, from a level piece by the value",
      len(heads(L)) == 1 and near(heads(L)[0][0], near_rim)
      and abs(math.hypot(*near_rim) - 50) < 1e-9
      and abs(turn[1] - 60) < 1e-9 and abs(end[1] - 60) < 1e-9
      and near(L.text, (120, 60)) and not crosses(L, box), L)

side_a, side_b = ((0, 0), (200, 0)), ((0, 0), (0, 60))
L = dimlines.angle((0, 0), 0.0, math.pi / 2, (side_a, side_b), (70, 70),
                   box, 1.0)
r = math.hypot(70, 70)
check("an angle is an arc from one line to the other",
      any(near(h[0], (r, 0), 1e-6) for h in heads(L))
      and any(near(h[0], (0, r), 1e-6) for h in heads(L)), heads(L))
check("  its value on it", near(L.text, (70, 70)) and not crosses(L, box))
check("  and the line that stops short of it run on out to it",
      any(near(s[0], (0, 69)) and near(s[-1], (0, r + 7))
          for s in L.strokes if len(s) == 2))
L = dimlines.angle((0, 0), 0.0, math.pi / 2, (side_a, side_b), (-70, -70),
                   box, 1.0)
check("placed in the angle opposite, it is drawn there",
      near(L.text, (-70, -70))
      and any(near(h[0], (-r, 0), 1e-6) for h in heads(L)), heads(L))

print("in a sketch")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1400, 900)
win.show()
app.processEvents()
ed = win.editor
vp = win.viewport


def settle(ms=400):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def arrow(cid):
    """How long an arrow of a dimension is drawn, in the sketch."""
    c = s.constraints[cid]
    laid = ed._lay_out_dimension(c, None, ed._dimension_label(c))
    tip = next(q for q in laid.strokes if len(q) == 4)
    return math.dist(tip[0], ((tip[1][0] + tip[2][0]) / 2,
                              (tip[1][1] + tip[2][1]) / 2))


win.new_document(prompt=False)
settle(400)
win.start_sketch_on_plane("XY")
settle(600)
s = ed.sketch

lid_h = s.add_line((0.0, 0.0), (40.0, 0.0))
pa, pb = s.entities[lid_h].points
s.add_constraint("horizontal", entities=[lid_h])
s.add_constraint("fix", points=[pa])
cid_h = s.add_constraint("distance", points=[pa, pb], value=40.0)
s.constraints[cid_h].label_offset = (0.0, 12.0)
lid_v = s.add_line((60.0, 0.0), (60.0, 30.0))
pc, pd = s.entities[lid_v].points
s.add_constraint("vertical", entities=[lid_v])
s.add_constraint("fix", points=[pc])
cid_v = s.add_constraint("distance_y", points=[pc, pd], value=30.0)
s.constraints[cid_v].label_offset = (12.0, 0.0)

ed.solve()
vp.set_view("top")
vp.fit_all()
settle(300)
ed.render()
settle(200)

scale = vp.pixel_scale()
check("a fit takes in the values", all(
    0 < x < vp.width() and 0 < y < vp.height() for x, y in (
        vp.project(ed._to3d(p)) for p in ((20.0, 12.0), (72.0, 15.0)))))
for name, cid, middle in (("horizontal", cid_h, (20.0, 12.0)),
                          ("vertical", cid_v, (72.0, 15.0))):
    text, at = ed._dim_labels[cid]
    w = len(text) * ed.LABEL_HEIGHT * ed.LABEL_CHAR * scale
    h = ed.LABEL_HEIGHT * scale
    check("the %s value stands in its line" % name,
          near((at[0] + w / 2, at[1] + h / 2), middle, scale), (at, middle))
    x, y = vp.project(ed._to3d(middle))
    uv = vp.plane_point(x, y)
    check("  and a click on it picks the dimension",
          uv is not None and ed.pick_dimension(uv[0], uv[1]) == cid, uv)

circle = s.add_circle((20.0, 60.0), 8.0)
other = s.add_line((0.0, 0.0), (30.0, 30.0))
for kind, entities, value, says in (
        ("radius", [circle], 8.0, "8"), ("diameter", [circle], 16.0, "16"),
        ("angle", [lid_h, other], 45.0, "45")):
    cid = s.add_constraint(kind, entities=entities, value=value)
    said = ed._dimension_label(s.constraints[cid])
    check("the %s says only its size" % kind, said == says, said)
    del s.constraints[cid]

cid = s.add_constraint("distance_pl", points=[pb, pc, pd], value=40.0)
c = s.constraints[cid]
c.linear_diameter, c.label_offset = True, (0.0, 40.0)
tips = sorted(h[0][0] for h in heads(
    ed._lay_out_dimension(c, None, ed._dimension_label(c))))
check("a diameter about an axis goes right across it",
      ed._dimension_label(c) == "ø40" and len(tips) == 2
      and abs(tips[0] - 40.0) < 0.01 and abs(tips[1] - 80.0) < 0.01, tips)
del s.constraints[cid]

before = arrow(cid_h)
drawn = list(vp._overlay)
vp.view.SetZoom(3.0, True)
vp._watch_span()
settle(300)
check("zoomed in, it is drawn again", vp._overlay and all(
    a is not b for a in drawn for b in vp._overlay))
check("  its arrows the same on screen",
      abs(before / arrow(cid_h) - 3.0) < 0.05, (before, arrow(cid_h)))

s.constraints[cid_h].label_offset = (0.0, 0.0)
ed.render()
check("one nobody placed is drawn clear of what it measures",
      ed._dim_labels[cid_h][1][1] > 5 * vp.pixel_scale(),
      ed._dim_labels[cid_h])
s.constraints[cid_h].label_offset = (0.0, 12.0)

win.finish_sketch()
settle(300)
feature = list(win.document.sketch_features())[0]
if win.browser.is_sketch_hidden(feature.id, win.document):
    win.document.set_sketch_visible(feature.id, True)
win._draw_visible_sketches()
shown = [one for one in ed._dims_shown]
check("left visible, the sketch shows them outside it too", len(shown) == 1,
      shown)
if shown:
    vp.view.SetZoom(0.4, True)
    vp._watch_span()
    settle(300)
    check("  and they keep their size there as well",
          len(ed._dims_shown) == 1
          and ed._dims_shown[0][3][0] is not shown[0][3][0]
          and shown[0][3][0] not in vp._overlay)

print("closing with a drawing still owed")
win.document.modified = False
win.close()
settle(100)
check("the view's window went with it", not vp.internalWinId())
# told by asking, not by crashing: a stand-in counts what reaches the view
asked = []


class Gone:
    def Redraw(self):
        asked.append(1)


real, vp.view = vp.view, Gone()
vp.redraw()
vp.view = real
check("and nothing is drawn into it", not asked)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
