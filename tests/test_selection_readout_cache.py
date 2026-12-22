"""Selection live readout must cache volume/area measurements and never freeze
the GUI main thread when clicking an uncached freeform/B-spline solid or face.
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtCore, QtWidgets
from inventcraft.core import document as core_doc, kernel
from inventcraft.core.features import LoftFeature, NEW_BODY, SketchFeature, WorkPlaneFeature
from inventcraft.ui.inspect6_ui import LiveReadout

FAILS = []


def check(name: str, ok: bool, detail="") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}"
          + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def settle(ms: int = 200) -> None:
    app = QtWidgets.QApplication.instance()
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

# Build a B-spline loft solid (3 offset circles with shifting centres)
doc = core_doc.Document()
wp1 = WorkPlaneFeature(name="WP1", base="XY", offset="15")
wp2 = WorkPlaneFeature(name="WP2", base="XY", offset="30")
doc.add_feature(wp1)
doc.add_feature(wp2)

sk0 = SketchFeature(name="Sk0", plane_ref="XY")
sk0.sketch.add_circle((0.0, 0.0), 12.0)
doc.add_feature(sk0)

sk1 = SketchFeature(name="Sk1", plane_ref="WP1")
sk1.sketch.add_circle((4.0, 2.0), 9.0)
doc.add_feature(sk1)

sk2 = SketchFeature(name="Sk2", plane_ref="WP2")
sk2.sketch.add_circle((0.0, 4.0), 11.0)
doc.add_feature(sk2)

loft = LoftFeature(name="Loft1", operation=NEW_BODY, body_name="Solid1")
loft.sections = [sk0.id, sk1.id, sk2.id]
doc.add_feature(loft)
doc.rebuild()
solid = doc.bodies[0].shape
faces = kernel.faces(solid)
# Find the curved B-spline side face
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_BSplineSurface
bspline_face = next(
    (f for f in faces if BRepAdaptor_Surface(f).GetType() == GeomAbs_BSplineSurface),
    faces[0],
)

# 1. kernel.volume() must use the _MEASURES cache (1 integration, not 2)
kernel.forget()
calls = [0]
orig_integrate = kernel._integrate


def _counted_integrate(piece, what):
    calls[0] += 1
    return orig_integrate(piece, what)


kernel._integrate = _counted_integrate
try:
    v1 = kernel.volume(solid)
    v2 = kernel.volume(solid)
    check("kernel.volume() caches across repeated calls",
          calls[0] == 1 and abs(v1 - v2) < 1e-9, f"calls={calls[0]}")

    calls[0] = 0
    a1 = kernel.surface_area(bspline_face)
    a2 = kernel.surface_area(bspline_face)
    check("kernel.surface_area() caches across repeated calls",
          calls[0] == 1 and abs(a1 - a2) < 1e-9, f"calls={calls[0]}")
finally:
    kernel._integrate = orig_integrate

# 2. LiveReadout.update_from_view() does not block the GUI thread on an
#    uncached freeform solid or B-spline face, then fills in asynchronously.
class _DummyViewport:
    def __init__(self, shapes):
        self._shapes = shapes

    def selected_shapes(self):
        return list(self._shapes)


class _DummyHost:
    def __init__(self, shapes):
        self.viewport = _DummyViewport(shapes)
        self.active_document = doc
        self.measure_dialog = None


kernel.forget()
host = _DummyHost([solid])
readout = LiveReadout(host)

# Artificially delay _integrate to prove update_from_view() returns immediately
# without waiting for BRepGProp on the GUI thread.
def _slow_integrate(piece, what):
    time.sleep(1.0)
    return orig_integrate(piece, what)


# the app has the workers loaded long before anything is selected, so
# their one-off import is not part of what a click costs
from inventcraft.core import workers  # noqa: E402,F401

kernel._integrate = _slow_integrate
try:
    t0 = time.perf_counter()
    readout.update_from_view()
    dt_first = time.perf_counter() - t0
    check("LiveReadout returns immediately (not after the 1 s it takes) on uncached B-spline solid",
          dt_first < 0.5, f"blocked for {dt_first * 1000:.1f}ms")

    # Wait for background readout to finish and update the label
    deadline = time.monotonic() + 8.0
    while "Volume" not in readout.text() and time.monotonic() < deadline:
        settle(30)
    check("LiveReadout populates Body Volume asynchronously once ready",
          readout.text().startswith("Body: Volume"), readout.text())

    # Second click on the same solid is now cached and synchronous (<20ms)
    t0 = time.perf_counter()
    readout.update_from_view()
    dt_second = time.perf_counter() - t0
    check("second click on cached solid is synchronous and instant (<20ms)",
          dt_second < 0.02 and readout.text().startswith("Body: Volume"),
          f"dt={dt_second * 1000:.1f}ms text={readout.text()!r}")

    # Clearing selection while a slow background readout is in flight must not
    # be overwritten by the stale result.
    kernel.forget()
    readout.update_from_view()
    host.viewport._shapes = []
    readout.update_from_view()
    settle(1500)
    check("clearing selection cancels stale background readout",
          readout.text() == "", readout.text())
finally:
    kernel._integrate = orig_integrate

print()
print("all passed" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
