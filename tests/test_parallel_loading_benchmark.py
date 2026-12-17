"""Synthetic heavy multi-body part benchmark and regression test for parallel
DAG rebuilds, disk result caching, and lazy ModelBrowser volume tooltips.

Builds a self-contained ~85-feature multi-body part modeled after a real
multi-runner intake/adapter manifold:
  - 2 flange plates (NEW_BODY extrudes)
  - 3 curved 7-section hollow B-spline runners (work planes, outer loft,
    inner lumen loft, top/bottom cap extrudes, and B-spline boolean cut)
  - 1 trailing face-referenced work plane (serial tail barrier)

Measures and verifies:
  1. Cold serial vs. cold parallel DAG rebuild (exact solids/faces/volume parity)
  2. Warm disk-cache reload after parallel rebuild
  3. Eager body volume integration vs. lazy ModelBrowser.refresh()
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtWidgets

from inventcraft.core import compute, document as core_doc, kernel, workers
from inventcraft.core.features import (
    CUT, JOIN, NEW_BODY, CombineFeature, ExtrudeFeature, LoftFeature,
    SketchFeature, WorkPlaneFeature,
)
from inventcraft.core.naming import RefSet
from inventcraft.ui.browser import ModelBrowser

FAILS = []


def check(name: str, ok: bool, detail="") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}"
          + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def build_synthetic_manifold() -> core_doc.Document:
    """Create a ~85-feature multi-body hollow B-spline loft part."""
    doc = core_doc.Document()

    # 2 flange plates (bottom and top)
    for fname, z_off in (("Flange_Bottom", 0.0), ("Flange_Top", 72.0)):
        if z_off > 0:
            wp = WorkPlaneFeature(name=f"WP_{fname}", base="XY",
                                  offset=f"{z_off}")
            doc.add_feature(wp)
            pref = wp.name
        else:
            pref = "XY"
        sk = SketchFeature(name=f"Sk_{fname}", plane_ref=pref)
        sk.sketch.add_rectangle((-55.0, -20.0), (55.0, 20.0))
        doc.add_feature(sk)
        ext = ExtrudeFeature(name=f"Ext_{fname}", operation=NEW_BODY,
                             body_name=fname)
        ext.profiles.add(sk.id, (0.0, 0.0))
        ext.distance = "6"
        doc.add_feature(ext)

    # 3 curved 7-section hollow B-spline runners
    n_sections = 7
    z_levels = [6.0 + i * 11.0 for i in range(n_sections)]
    for r_idx, x_base in enumerate((-34.0, 0.0, 34.0), start=1):
        outer_sk_ids = []
        inner_sk_ids = []
        for s_idx, z in enumerate(z_levels):
            t = s_idx / (n_sections - 1)
            # Gentle S-curve sweep so OCCT builds true B-spline loft faces
            cx = x_base + 7.5 * math.sin(t * math.pi)
            cy = 5.5 * math.sin(t * 2.0 * math.pi)
            r_out = 10.5 - 1.2 * math.sin(t * math.pi)
            r_in = r_out - 2.6

            wp = WorkPlaneFeature(name=f"WP_R{r_idx}_S{s_idx}", base="XY",
                                  offset=f"{z:.2f}")
            doc.add_feature(wp)

            sko = SketchFeature(name=f"Sk_R{r_idx}_Out_S{s_idx}",
                                plane_ref=wp.name)
            sko.sketch.add_circle((cx, cy), r_out)
            doc.add_feature(sko)
            outer_sk_ids.append(sko.id)

            ski = SketchFeature(name=f"Sk_R{r_idx}_In_S{s_idx}",
                                plane_ref=wp.name)
            ski.sketch.add_circle((cx, cy), r_in)
            doc.add_feature(ski)
            inner_sk_ids.append(ski.id)

        outer_name = f"Runner_R{r_idx}"
        inner_name = f"Lumen_R{r_idx}"

        loft_out = LoftFeature(name=f"Loft_Out_R{r_idx}", operation=NEW_BODY,
                               body_name=outer_name)
        loft_out.sections = outer_sk_ids
        doc.add_feature(loft_out)

        loft_in = LoftFeature(name=f"Loft_In_R{r_idx}", operation=NEW_BODY,
                              body_name=inner_name)
        loft_in.sections = inner_sk_ids
        doc.add_feature(loft_in)

        # Extend lumen past top & bottom caps (mirrors real adapter cuts)
        cap_bot = ExtrudeFeature(name=f"Ext_R{r_idx}_BotCap", operation=JOIN,
                                 solids=[inner_name])
        cap_bot.profiles.add(inner_sk_ids[0], (x_base, 0.0))
        cap_bot.distance = "4"
        cap_bot.direction = "flipped"
        doc.add_feature(cap_bot)

        cap_top = ExtrudeFeature(name=f"Ext_R{r_idx}_TopCap", operation=JOIN,
                                 solids=[inner_name])
        cap_top.profiles.add(inner_sk_ids[-1], (x_base, 0.0))
        cap_top.distance = "4"
        doc.add_feature(cap_top)

        cut = CombineFeature(name=f"Hollow_Runner_R{r_idx}", operation=CUT,
                             base=outer_name, tools=[inner_name])
        doc.add_feature(cut)

    return doc


def body_stats(doc: core_doc.Document):
    return {
        "ok": doc.last_report.ok,
        "errors": list(doc.last_report.errors),
        "solids": len(kernel.solids(doc.shape)) if doc.shape else 0,
        "faces": len(kernel.faces(doc.shape)) if doc.shape else 0,
        "vol": round(kernel.volume(doc.shape), 2) if doc.shape else 0.0,
    }


def main() -> int:
    print("Building synthetic multi-body hollow-loft manifold...")
    doc = build_synthetic_manifold()

    # Build once serially to attach a real face-referenced trailing work plane
    os.environ["INVENTCRAFT_NO_WORKERS"] = "1"
    core_doc.RESULTS_ON_DISK = False
    doc.rebuild()
    faces = kernel.faces(doc.shape)
    refs = RefSet()
    refs.capture_from(doc.shape, "face", [faces[0]])
    trailing = WorkPlaneFeature(name="Limit_Face_Plane", base="XY", offset="5")
    trailing.face_ref = refs.refs[0]
    doc.add_feature(trailing)
    print(f"Synthetic part: {len(doc.features)} features, "
          f"{len(doc.bodies)} solid bodies (+ trailing face-ref WorkPlane)")

    with tempfile.TemporaryDirectory() as tmpdir:
        part_path = os.path.join(tmpdir, "Synthetic_Manifold.icpart")
        doc.save(part_path)

        # 1. Cold Serial Rebuild
        os.environ["INVENTCRAFT_NO_WORKERS"] = "1"
        core_doc.RESULTS_ON_DISK = False
        t0 = time.perf_counter()
        d_ser = core_doc.Document.load(part_path)
        t_ser = time.perf_counter() - t0
        s_ser = body_stats(d_ser)
        l_ser = d_ser.planes.get("Limit_Face_Plane")
        print(f"  Cold serial rebuild:   {t_ser:.2f}s | {s_ser}")
        check("serial rebuild succeeds with 5 solid bodies",
              s_ser["ok"] and s_ser["solids"] == 5, s_ser)

        # 2. Cold Parallel DAG Rebuild (pre-warmed pool as after app startup)
        os.environ.pop("INVENTCRAFT_NO_WORKERS", None)
        core_doc.RESULTS_ON_DISK = True
        helpers = workers.pool()
        helpers.start(min(5, workers.capacity()))
        helpers.wait_ready(timeout=30)

        d_probe = core_doc.Document.load(part_path, build=False)
        plan = compute.independent_body_branches(d_probe, len(d_probe.features))
        check("prefix DAG detects 5 independent branches before trailing plane",
              plan is not None and len(plan[0]) == 5,
              None if plan is None else len(plan[0]))

        # First cold parallel build (populates disk cache too)
        core_doc.RESULTS_ON_DISK = False
        t0 = time.perf_counter()
        d_par = core_doc.Document.load(part_path)
        t_par = time.perf_counter() - t0
        s_par = body_stats(d_par)
        l_par = d_par.planes.get("Limit_Face_Plane")
        print(f"  Cold parallel rebuild: {t_par:.2f}s "
              f"({t_ser / max(t_par, 1e-6):.2f}x speedup) | {s_par}")
        check("parallel rebuild matches serial solids, faces, and volume",
              s_par["ok"] and s_par["solids"] == s_ser["solids"]
              and s_par["faces"] == s_ser["faces"]
              and abs(s_par["vol"] - s_ser["vol"]) < 1e-1,
              (s_ser, s_par))
        check("trailing face-ref work plane matches serial origin and normal",
              l_ser is not None and l_par is not None
              and all(abs(a - b) < 1e-3 for a, b in zip(l_ser.origin, l_par.origin))
              and all(abs(a - b) < 1e-4 for a, b in zip(l_ser.normal, l_par.normal)))

        # 3. Populate disk cache via parallel build and verify warm reload
        core_doc.RESULTS_ON_DISK = True
        d_cache_write = core_doc.Document.load(part_path)
        t0 = time.perf_counter()
        d_warm = core_doc.Document.load(part_path)
        t_warm = time.perf_counter() - t0
        s_warm = body_stats(d_warm)
        print(f"  Warm cache reload:     {t_warm:.2f}s "
              f"({t_ser / max(t_warm, 1e-6):.1f}x speedup) | {s_warm}")
        check("warm disk-cache reload matches serial geometry and is fast",
              s_warm["ok"] and s_warm["solids"] == s_ser["solids"]
              and abs(s_warm["vol"] - s_ser["vol"]) < 1e-1
              and t_warm < max(1.0, t_ser * 0.5),
              (t_warm, s_warm))

        # 4. ModelBrowser.refresh() eager vs lazy volume tooltip timing
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
        kernel.forget()
        t0 = time.perf_counter()
        for b in d_par.bodies:
            if b.valid:
                kernel.volume_and_centre(b.shape)
        t_eager = time.perf_counter() - t0

        kernel.forget()
        browser = ModelBrowser()
        t0 = time.perf_counter()
        browser.set_document(d_par)
        t_lazy = time.perf_counter() - t0
        print(f"  Tree volume eager vs lazy refresh: "
              f"{t_eager * 1000:.1f}ms -> {t_lazy * 1000:.1f}ms "
              f"({t_eager / max(t_lazy, 1e-6):.1f}x faster)")
        check("lazy ModelBrowser.refresh() avoids eager volume integration",
              t_lazy < max(0.25, t_eager),
              f"eager={t_eager:.3f}s lazy={t_lazy:.3f}s")

        helpers.shutdown()

    print()
    print("all passed" if not FAILS else f"FAILED: {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
