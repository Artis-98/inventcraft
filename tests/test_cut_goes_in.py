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
    ExtrudeFeature, PrimitiveFeature, SketchFeature,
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


def extrude_from(height):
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
    win.new_feature(ExtrudeFeature)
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

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
