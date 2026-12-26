"""A fit takes in a sketch, open or finished, from the ViewCube too.

A sketch is overlay, which OCCT leaves out of a fit.  The ViewCube turned
the view and kept whatever zoom there was, and a finished sketch with no
solid yet was missed by every fit.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core.features import PrimitiveFeature             # noqa: E402
from inventcraft.ui.main_window import MainWindow                  # noqa: E402
from inventcraft.ui.theme import stylesheet                        # noqa: E402

FAILS = []
NONE = QtCore.Qt.NoModifier

app = QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1400, 900)
win.show()
app.processEvents()
ed = win.editor
vp = win.viewport


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def rectangle(w, h, cx=0.0):
    """A new part with one rectangle being drawn; its corners in space."""
    win.new_document(prompt=False)
    win.start_sketch_on_plane("XY")
    app.processEvents()
    vp.finish_animation()
    ed.snap_grid = False
    ed.set_tool("rect_centre")
    for u, v in ((cx, 0.0), (cx + w / 2, h / 2)):
        ed._on_move(u, v, NONE)
        ed._on_click(u, v, NONE)
    ed.set_tool("select")
    app.processEvents()
    return [ed.sketch.plane.to_3d(cx + a * w / 2, b * h / 2)
            for a in (-1, 1) for b in (-1, 1)]


def framed(points):
    """(all on screen, the share of the window they take)."""
    at = [vp.project(p) for p in points]
    xs, ys = [p[0] for p in at], [p[1] for p in at]
    inside = (min(xs) >= 0 and max(xs) <= vp.width()
              and min(ys) >= 0 and max(ys) <= vp.height())
    return inside, max((max(xs) - min(xs)) / vp.width(),
                       (max(ys) - min(ys)) / vp.height())


def cube_faces():
    """A spot on each of the faces the cube shows."""
    spots = [(x, y) for y in range(20, 200, 6)
             for x in range(vp.width() - 190, vp.width() - 10, 6)
             if vp.over_cube(x, y)]
    if not spots:
        return []
    cx = sum(p[0] for p in spots) // len(spots)
    cy = sum(p[1] for p in spots) // len(spots)
    return [(cx, cy + 14), (cx - 20, cy - 4), (cx + 20, cy - 4)]


def from_the_cube(tag, points, least):
    vp.set_view("iso")
    faces = cube_faces()
    check("%s: the cube is there" % tag, bool(faces))
    for i, spot in enumerate(faces):
        for zoom in (0.2, 5.0):
            vp.set_view("iso")
            camera = vp.view.Camera()
            camera.SetScale(camera.Scale() * zoom)
            check("%s: face %d takes the click" % (tag, i),
                  vp.cube_click(*spot))
            vp.finish_animation()
            app.processEvents()
            inside, share = framed(points)
            check("%s: face %d fits it from zoom %g" % (tag, i, zoom),
                  inside and share > least, (inside, round(share, 2)))


print("a fit takes the sketch in")
for w, h, cx, least in ((50, 50, 0, 0.4), (500, 300, 0, 0.4),
                        (5, 5, 0, 0.4), (50, 50, 300, 0.05)):
    name = "%gx%g at %g" % (w, h, cx)
    corners = rectangle(w, h, cx)
    from_the_cube("drawing " + name, corners, least)
    win.finish_sketch()
    app.processEvents()
    vp.finish_animation()
    vp.fit_all()
    inside, share = framed(corners)
    check("finished %s: Fit All" % name, inside and share > least,
          (inside, round(share, 2)))
    from_the_cube("finished " + name, corners, least)

print("what is not on show is not fitted")
win.new_document(prompt=False)
app.processEvents()
check("a new part has forgotten the sketch", not vp.fit_shown, vp.fit_shown)
win.document.add_feature(PrimitiveFeature(kind="box", a="60", b="30", c="15"))
win.rebuild()
app.processEvents()
check("nor does a solid need one", not vp._fit_points())

print()
if FAILS:
    print("FAILED: %s" % FAILS)
    sys.exit(1)
print("all passed")
