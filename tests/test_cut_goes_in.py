"""Cut chosen in the Extrude panel turns the extrusion into the part, as
Inventor's does, and Join turns it back out.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

from inventcraft.core import kernel                                 # noqa: E402
from inventcraft.core.features import (                             # noqa: E402
    ExtrudeFeature, PrimitiveFeature, SheetFaceFeature, SketchFeature,
)
from inventcraft.core.sketch import SketchPlane                     # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
app.processEvents()


def extrude_from(height, **preset):
    """A box from z 0 to 20, a circle on a plane at this height facing up,
    and the panel open on its extrusion."""
    win.new_document(prompt=False)
    win.document.add_feature(PrimitiveFeature(kind="box", a="40", b="40",
                                              c="20"))
    win.rebuild()
    xs = kernel.bounding_box(win.document.shape)
    middle = ((xs[0] + xs[3]) / 2, (xs[1] + xs[4]) / 2, xs[2] + height)
    feature = SketchFeature()
    feature.sketch.plane = SketchPlane(middle, (0.0, 0.0, 1.0),
                                       (1.0, 0.0, 0.0), "Middle")
    feature.sketch.add_circle((0.0, 0.0), 5.0)
    win.document.add_feature(feature)
    win.rebuild()
    win.new_feature(ExtrudeFeature, **preset)
    for _ in range(5):
        app.processEvents()
    panel = win._active_dialog
    if not len(panel.feature.profiles):
        panel.on_profile_clicked(feature.id, (0.0, 0.0))
    return panel


def choose(control, key):
    control._buttons[key].click()
    app.processEvents()


def volume():
    return kernel.volume(win.document.shape)


FULL = 40.0 * 40.0 * 20.0

print("a sketch on the top face")
panel = extrude_from(20.0)
choose(panel.operation, "join")
check("a join goes out", panel.direction.value() == "default")
choose(panel.operation, "cut")
check("a cut goes in", panel.direction.value() == "flipped",
      panel.direction.value())
check("and takes material away", volume() < FULL - 1.0, volume())
choose(panel.operation, "join")
check("join again goes out again", panel.direction.value() == "default")
choose(panel.operation, "cut")
choose(panel.direction, "default")
check("a direction picked by hand stays", panel.direction.value() == "default")
choose(panel.operation, "intersect")
check("and is not turned by the next choice",
      panel.direction.value() == "default")
choose(panel.operation, "join")
choose(panel.direction, "symmetric")
choose(panel.operation, "cut")
check("Symmetric is left alone", panel.direction.value() == "symmetric")
panel.cancel()

print("a sketch on the bottom, the part already ahead of it")
panel = extrude_from(0.0)
choose(panel.operation, "cut")
check("a cut keeps going into the part",
      panel.direction.value() == "default")
panel.cancel()

print("a sketch clear above the part")
panel = extrude_from(30.0)
choose(panel.operation, "cut")
check("a cut goes down to it", panel.direction.value() == "flipped")
panel.cancel()

print("opened as a cut, by Cut on the Sheet Metal tab")
panel = extrude_from(20.0, operation="cut")
check("it goes in by itself", panel.direction.value() == "flipped"
      and volume() < FULL - 1.0, (panel.direction.value(), volume()))
choose(panel.direction, "default")
check("the other way by hand stays", panel.direction.value() == "default")
panel.distance.set_text("7")
panel.preview()
app.processEvents()
check("  also after the next change", panel.direction.value() == "default")
panel.cancel()
panel = extrude_from(0.0, operation="cut")
check("with the part ahead it stays", panel.direction.value() == "default"
      and volume() < FULL - 1.0, volume())
panel.cancel()

print("the first cut in a sheet, on nothing but its Face")
win.new_document(prompt=False)
win.convert_to_sheet_metal()
outline = SketchFeature()
outline.sketch.add_rectangle((0.0, 0.0), (40.0, 30.0))
win.document.add_feature(outline)
win.rebuild()
win.new_feature(SheetFaceFeature)
app.processEvents()
panel = win._active_dialog
if not len(panel.feature.profiles):
    panel.on_profile_clicked(outline.id, (20.0, 15.0))
panel.commit()
app.processEvents()
top = kernel.bounding_box(win.document.shape)[5]
sheet = volume()
ring = SketchFeature()
ring.sketch.plane = SketchPlane((20.0, 15.0, top), (0.0, 0.0, 1.0),
                                (1.0, 0.0, 0.0), "Top")
ring.sketch.add_circle((0.0, 0.0), 5.0)
win.document.add_feature(ring)
win.rebuild()
win.new_feature(ExtrudeFeature, operation="cut")
app.processEvents()
panel = win._active_dialog
if not len(panel.feature.profiles):
    panel.on_profile_clicked(ring.id, (0.0, 0.0))
app.processEvents()
check("it asks how it meets the sheet", panel.operation is not None
      and panel.operation.value() == "cut")
check("and goes in", panel.direction.value() == "flipped"
      and volume() < sheet - 1.0, (panel.direction.value(), volume(), sheet))
panel.cancel()

print("a saved cut that points away, opened again and closed with OK")
import tempfile  # noqa: E402
for on, way, takes in ((20.0, "default", False), (20.0, "flipped", True),
                       (0.0, "default", True)):
    panel = extrude_from(on, operation="cut")
    choose(panel.direction, way)
    panel.commit()
    app.processEvents()
    path = os.path.join(tempfile.mkdtemp(prefix="ic_cut_"), "Cut.icpart")
    win.document.save(path)
    win.document.modified = False
    win.close_entry(win.session.active)
    win.open_path(path)
    app.processEvents()
    size, cut = volume(), win.document.features[-1]
    check("%s from %g: opens as it was" % (way, on),
          cut.reversed == (way == "flipped")
          and (size < FULL - 1.0) == takes, (cut.reversed, size))
    win.edit_feature(cut.id)
    app.processEvents()
    panel = win._active_dialog
    check("  opened to edit it points the same way",
          panel.direction.value() == way, panel.direction.value())
    panel.distance.set_text("11")
    panel.preview()
    app.processEvents()
    check("  and after a change", panel.direction.value() == way)
    panel.commit()
    app.processEvents()
    cut = win.document.features[-1]
    check("  and closed with OK", cut.reversed == (way == "flipped")
          and cut.distance.startswith("11")
          and (volume() < FULL - 1.0) == takes, (cut.reversed, volume()))
    win.document.modified = False

print("the arrow pulled through the sketch")


def pull(panel, *spots):
    """Grab the arrow where it is and take its end to these heights along
    the way it pointed, one drag; the operation and direction at each."""
    at = panel.distance.value()
    panel._handle_started(at)
    out = []
    for spot in spots:
        panel._handle_moved(float(spot))
        app.processEvents()
        out.append((panel.operation.value(), panel.direction.value()))
    panel._handle_finished(float(spots[-1]))
    app.processEvents()
    return out


panel = extrude_from(20.0)
choose(panel.operation, "join")
got = pull(panel, 15, -5, 8, -6)
check("into the part it cuts, back out it joins",
      got == [("join", "default"), ("cut", "flipped"), ("join", "default"),
              ("cut", "flipped")], got)
check("  as deep as it was pulled, and it takes material away",
      abs(panel.distance.value() - 6) < 1e-6
      and abs(FULL - volume() - 6 * 3.14159265 * 25) < 1.0,
      (panel.distance.value(), FULL - volume()))
got = pull(panel, 3, -9)
check("another drag, from the cut, brings it out as a join",
      got == [("cut", "flipped"), ("join", "default")], got)
check("  and it adds material", volume() > FULL + 100.0, volume())
panel.cancel()

panel = extrude_from(0.0)
choose(panel.operation, "join")
got = pull(panel, -5, 4)
check("a join into the part, picked by hand, is that again coming back",
      got == [("join", "flipped"), ("join", "default")], got)
panel.cancel()

panel = extrude_from(20.0)
choose(panel.operation, "intersect")
got = pull(panel, 5, -5)
check("Intersect stays Intersect", {o for o, _d in got} == {"intersect"},
      got)
panel.cancel()

panel = extrude_from(10.0)
choose(panel.operation, "join")
got = pull(panel, 5, -5)
check("with the part on both sides only the direction turns",
      got == [("join", "default"), ("join", "flipped")], got)
panel.cancel()

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
