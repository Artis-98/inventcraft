"""Correctness tests for Phase 1 (DAG scheduler & worker pool) and Phase 2
(portable wgpu GPU compute kernels for 3D CAM drop-cutter and AABB overlaps).
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import cam3d, compute, gpu, workers           # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import (                               # noqa: E402
    ExtrudeFeature, JOIN, NEW_BODY, SketchFeature,
)
from inventcraft.core.sketch import SketchPlane                     # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


print("hardware profile & routing")
prof = compute.hardware_profile()
check("hardware profile reports positive cores and RAM",
      prof.cpu_cores >= 1 and prof.ram_gb > 0, prof)
check("small CAM grid routes to CPU (avoids transfer overhead)",
      compute.choose_backend("CAM_HEIGHTFIELD", 10_000) == "cpu")
check("serial B-Rep always routes to CPU",
      compute.choose_backend("BREP_SERIAL", 10_000_000) == "cpu")
check("parallel B-Rep batch routes to worker pool when enabled",
      compute.choose_backend("BREP_PARALLEL", 8)
      == ("pool" if workers.ENABLED and workers.capacity() >= 2 else "cpu"))

print("DAG dependency level grouping")
doc = Document()
sk_ids = []
ext_ids = []
for i in range(4):
    sk = SketchFeature(name=f"S{i}")
    sk.sketch.plane = SketchPlane((0, 0, i * 10.0), (0, 0, 1), (1, 0, 0), f"P{i}")
    doc.add_feature(sk)
    sk_ids.append(sk.id)
    ex = ExtrudeFeature(name=f"E{i}", sketch_id=sk.id, distance="5",
                        operation=NEW_BODY)
    doc.add_feature(ex)
    ext_ids.append(ex.id)
join_ex = ExtrudeFeature(name="Join0", sketch_id=sk_ids[0], distance="3",
                         operation=JOIN)
doc.add_feature(join_ex)

levels = compute.dag_levels(doc.features)
check("all 4 independent sketches group into wave 0",
      set(levels[0]) == set(sk_ids), levels)
check("all 4 NEW_BODY extrudes group into wave 1",
      set(levels[1]) == set(ext_ids), levels)
check("serial JOIN mutation runs in its own wave",
      levels[2] == [join_ex.id], levels)

print("GPU compute kernels (equivalence vs CPU NumPy)")
if gpu.available():
    check("hardware GPU adapter detected", bool(prof.gpu_name), prof)
    # 1. 3D CAM drop-cutter (ball & bull nose, including -inf cells & allowance)
    rng = np.random.default_rng(42)
    ny, nx, res = 160, 160, 0.25
    grid = cam3d.Grid(0.0, 0.0, res, nx, ny)
    yy, xx = np.mgrid[0:ny, 0:nx]
    H = (12.0 * np.exp(-((xx - 80) ** 2 + (yy - 80) ** 2) / 900.0)
         + 2.0 * np.sin(xx * 0.1))
    H[:5, :5] = -np.inf

    for label, tool, allow in (
        ("ball nose", cam3d.Tool("ball", 6.0), 0.0),
        ("bull nose + allowance", cam3d.Tool("bull", 8.0, 1.5), 0.2),
    ):
        os.environ["INVENTCRAFT_NO_GPU"] = "1"
        cpu_out = cam3d.cutter_field(H, grid, tool, allowance=allow)
        os.environ.pop("INVENTCRAFT_NO_GPU", None)
        gpu_out = gpu.cutter_field_gpu(H, res, tool, allowance=allow)
        finite = np.isfinite(cpu_out) & np.isfinite(gpu_out)
        err = float(np.max(np.abs(cpu_out[finite] - gpu_out[finite])))
        check(f"GPU cutter_field matches CPU ({label})",
              err < 1e-4 and np.array_equal(np.isfinite(cpu_out),
                                            np.isfinite(gpu_out)),
              f"max_err={err:.2e}")

    # 2. Broad-phase AABB overlaps (300 x 300 = 90k pairs)
    lo_a = rng.uniform(0, 100, size=(300, 3))
    hi_a = lo_a + rng.uniform(1, 15, size=(300, 3))
    boxes_a = np.hstack([lo_a, hi_a])
    lo_b = rng.uniform(0, 100, size=(300, 3))
    hi_b = lo_b + rng.uniform(1, 15, size=(300, 3))
    boxes_b = np.hstack([lo_b, hi_b])

    gpu_pairs = gpu.aabb_overlaps_gpu(boxes_a, boxes_b, tol=0.5)
    os.environ["INVENTCRAFT_NO_GPU"] = "1"
    cpu_pairs = compute.aabb_overlaps(boxes_a, boxes_b, tol=0.5)
    os.environ.pop("INVENTCRAFT_NO_GPU", None)
    check("GPU AABB overlaps match CPU exactly",
          len(gpu_pairs) > 0 and np.array_equal(gpu_pairs, cpu_pairs),
          (len(gpu_pairs), len(cpu_pairs)))
else:
    print("  SKIP  no hardware GPU available in this environment")

# ---------------------------------------------------------------- prefix DAG & cold estimate
from inventcraft.core import document as core_doc
from inventcraft.core.features import (
    CombineFeature, ExtrudeFeature, LoftFeature, NEW_BODY, SketchFeature,
    WorkPlaneFeature,
)

# Build a synthetic multi-body document with 2 heavy branches followed by a
# face-referenced WorkPlaneFeature at the end (like Adapter_Driver_v10 Limit_1).
doc = core_doc.Document()
for idx, (bname, x0) in enumerate((("BodyA", 0.0), ("BodyB", 40.0))):
    wp = WorkPlaneFeature(name=f"WP_{bname}", base="XY", offset="10")
    doc.add_feature(wp)
    sk1 = SketchFeature(name=f"Sk1_{bname}", plane_ref="XY")
    sk1.sketch.add_circle((x0, 0.0), 5.0)
    doc.add_feature(sk1)
    sk2 = SketchFeature(name=f"Sk2_{bname}", plane_ref=f"WP_{bname}")
    sk2.sketch.add_circle((x0, 0.0), 4.0)
    doc.add_feature(sk2)
    loft = LoftFeature(name=f"Loft_{bname}", operation=NEW_BODY,
                       body_name=bname)
    loft.sections = [sk1.id, sk2.id]
    doc.add_feature(loft)

# Trailing face-referenced work plane (serial barrier)
from inventcraft.core.naming import ShapeRef
trailing = WorkPlaneFeature(name="Limit_1", base="XY", offset="5")
trailing.face_ref = ShapeRef(kind="face")
doc.add_feature(trailing)

plan = compute.independent_body_branches(doc, len(doc.features))
check("prefix DAG finds independent branches before trailing face_ref plane",
      plan is not None and len(plan[0]) == 2
      and trailing.id not in plan[1],
      None if plan is None else (len(plan[0]), trailing.id in plan[1]))

# Cold estimate() weights unbuilt heavy features above REMOTE_AFTER
est = doc.estimate()
check("cold Document.estimate() weights heavy unbuilt features >= REMOTE_AFTER",
      est >= core_doc.REMOTE_AFTER,
      f"est={est:.3f}, REMOTE_AFTER={core_doc.REMOTE_AFTER}")

# ModelBrowser.refresh() must not synchronously call kernel.volume_and_centre
# on uncached solid bodies (tooltip volume is lazy).
from PySide6 import QtWidgets
from inventcraft.core import kernel
from inventcraft.ui.browser import ModelBrowser

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
box_doc = core_doc.Document()
sk = SketchFeature(name="SkBox", plane_ref="XY")
sk.sketch.add_rectangle((0.0, 0.0), (10.0, 10.0))
box_doc.add_feature(sk)
ext = ExtrudeFeature(name="ExtBox", operation=NEW_BODY, body_name="Solid1")
ext.profiles.add(sk.id, (5.0, 5.0))
ext.distance = "10"
box_doc.add_feature(ext)
box_doc.rebuild()
kernel.forget()

vol_calls = [0]
orig_vc = kernel.volume_and_centre


def _counted_vc(shape):
    vol_calls[0] += 1
    return orig_vc(shape)


kernel.volume_and_centre = _counted_vc
try:
    browser = ModelBrowser()
    browser.set_document(box_doc)
    check("ModelBrowser.refresh() does not call volume_and_centre on uncached bodies",
          vol_calls[0] == 0, f"calls={vol_calls[0]}")
finally:
    kernel.volume_and_centre = orig_vc

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
