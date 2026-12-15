"""Benchmark & resource-scaling analytics for InventCraft parallel CPU & GPU compute.

Sweeps worker counts (1, 2, 4, 6, 8, 12, 16, 20, 22) to measure wall time,
speedup, parallel efficiency, and total RSS memory, and benchmarks 3D CAM
drop-cutter height-field dilation on CPU NumPy vs. Vulkan GPU (wgpu-py).

Usage:
    .venv/bin/python tools/bench_parallel.py [--cores 1,2,4,6,8,12,16,20,22]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import time
from typing import Dict, List, Tuple

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from inventcraft.core import cam3d, workers                           # noqa: E402
from inventcraft.core.document import Document                        # noqa: E402
from inventcraft.core.features import (                               # noqa: E402
    CombineFeature, ExtrudeFeature, FilletFeature, NEW_BODY,
    PrimitiveFeature, SketchFeature,
)
from inventcraft.core.sketch import SketchPlane                       # noqa: E402


def _rss_mb(pid: int) -> float:
    """Resident Set Size of a Linux process in MB from /proc."""
    try:
        with open(f"/proc/{pid}/statm", "r", encoding="ascii") as f:
            pages = int(f.read().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
    except OSError:
        return 0.0


def _pool_rss_mb(pool: workers.Pool) -> float:
    total = _rss_mb(os.getpid())
    with pool._lock:
        for w in getattr(pool, "_workers", []):
            if getattr(w, "alive", False) and getattr(w, "pid", None):
                total += _rss_mb(w.pid)
    return total


def _make_sample_part(path: str) -> str:
    """A moderately complex parametric part (extruded airfoil + holes + fillet)."""
    doc = Document()
    doc.params.add("chord", "80")
    doc.params.add("span", "30")
    doc.params.add("thick", "12")
    sk = SketchFeature(name="Profile")
    sk.sketch.plane = SketchPlane((0, 0, 0), (0, 0, 1), (1, 0, 0), "XY")
    n, chord, thick = 17, 80.0, 0.12
    xs = [(1 - math.cos(math.pi * i / (n - 1))) / 2 for i in range(n)]

    def half(x):
        return 5 * thick * (0.2969 * math.sqrt(x) - 0.126 * x - 0.3516 * x * x
                            + 0.2843 * x ** 3 - 0.1015 * x ** 4)

    upper = [(chord * x, chord * half(x)) for x in reversed(xs)]
    ring = upper + [(chord * x, -chord * half(x)) for x in xs[1:]]
    sid = sk.sketch.add_spline(ring)
    lid = sk.sketch.add_line(ring[-1], ring[0])
    ends = sk.sketch.entities[sid].points
    sk.sketch.entities[lid].points = [ends[-1], ends[0]]
    doc.add_feature(sk)
    doc.add_feature(ExtrudeFeature(name="Wing", sketch_id=sk.id,
                                   distance="span", operation=NEW_BODY))
    # Add lightening holes cut through the wing to make each rebuild realistic
    hsk = SketchFeature(name="Holes")
    hsk.sketch.plane = SketchPlane((0, 0, 0), (0, 0, 1), (1, 0, 0), "XY")
    for cx in (15.0, 28.0, 41.0, 54.0):
        hsk.sketch.add_circle((cx, 0.0), 2.2)
    doc.add_feature(hsk)
    doc.add_feature(ExtrudeFeature(name="CutHoles", sketch_id=hsk.id,
                                   distance="span", operation="cut"))
    doc.rebuild()
    return doc.save(path)


def make_multibody_doc(n_ribs: int = 12) -> Document:
    """A single part with ``n_ribs`` independent bodies (DAG-parallelizable)."""
    doc = Document()
    for i in range(n_ribs):
        z = i * 18.0
        sk = SketchFeature(name=f"RibSketch_{i}")
        sk.sketch.plane = SketchPlane((0, 0, z), (0, 0, 1), (1, 0, 0),
                                      f"P{i}")
        n, chord, thick = 15, 60.0 + i * 2.0, 0.12
        xs = [(1 - math.cos(math.pi * k / (n - 1))) / 2 for k in range(n)]

        def half(x):
            return 5 * thick * (0.2969 * math.sqrt(x) - 0.126 * x
                                - 0.3516 * x * x + 0.2843 * x ** 3
                                - 0.1015 * x ** 4)

        upper = [(chord * x, chord * half(x)) for x in reversed(xs)]
        ring = upper + [(chord * x, -chord * half(x)) for x in xs[1:]]
        sid = sk.sketch.add_spline(ring)
        lid = sk.sketch.add_line(ring[-1], ring[0])
        ends = sk.sketch.entities[sid].points
        sk.sketch.entities[lid].points = [ends[-1], ends[0]]
        doc.add_feature(sk)
        doc.add_feature(ExtrudeFeature(name=f"Rib_{i}", sketch_id=sk.id,
                                       distance="6", operation=NEW_BODY))
    return doc


def bench_worker_scaling(core_counts: List[int], n_jobs: int = 24) -> List[Dict]:
    """Sweep worker counts on ``n_jobs`` independent parametric rebuilds."""
    tmp = tempfile.mkdtemp(prefix="ic_bench_par_")
    part_path = _make_sample_part(os.path.join(tmp, "airfoil"))
    with open(part_path, "rb") as f:
        part_bytes = f.read()
    # Prepare distinct variant files so bodycache does not short-circuit
    variant_paths = []
    for i in range(n_jobs):
        doc = Document.load(part_path)
        doc.params.set_expression("span", str(20.0 + i * 2.5))
        vp = doc.save(os.path.join(tmp, f"var_{i}"))
        variant_paths.append(vp)

    results = []
    base_wall = None

    print(f"\n=== CPU Worker Scaling Benchmark ({n_jobs} independent part rebuilds) ===")
    print(f"{'Workers':>7} | {'Startup(s)':>10} | {'Compute(s)':>10} | {'Parts/s':>8} | {'Speedup':>7} | {'Eff(%)':>6} | {'Total RAM(MB)':>13}")
    print("-" * 78)

    for n in core_counts:
        # Start pool and wait until all N workers are ready
        t_boot0 = time.perf_counter()
        pool = workers.Pool(size=n)
        pool.start(n)
        pool.wait_ready(timeout=60)
        startup_s = time.perf_counter() - t_boot0

        # Submit n_jobs rebuilds using "build" (with body cache off)
        t0 = time.perf_counter()
        futs = [pool.submit("build", path=vp)
                for vp in variant_paths]
        for f in futs:
            f.result(timeout=120)
        wall_s = time.perf_counter() - t0
        ram_mb = _pool_rss_mb(pool)
        pool.shutdown()

        if base_wall is None:
            base_wall = wall_s
        speedup = base_wall / wall_s if wall_s > 0 else 0.0
        eff = (speedup / n) * 100.0
        pps = n_jobs / wall_s if wall_s > 0 else 0.0
        row = {
            "workers": n,
            "startup_s": round(startup_s, 3),
            "compute_s": round(wall_s, 3),
            "parts_per_sec": round(pps, 2),
            "speedup": round(speedup, 2),
            "efficiency_pct": round(eff, 1),
            "total_ram_mb": round(ram_mb, 1),
        }
        results.append(row)
        print(f"{n:>7} | {startup_s:>10.2f} | {wall_s:>10.2f} | {pps:>8.2f} | {speedup:>6.2f}x | {eff:>5.1f}% | {ram_mb:>13.1f}")
    return results


def bench_multibody_dag(n_ribs: int = 12) -> Dict:
    """Measure single-part multi-body rebuild time."""
    print(f"\n=== Single-Part Multi-Body DAG Rebuild ({n_ribs} independent airfoil ribs) ===")
    doc = make_multibody_doc(n_ribs)
    t0 = time.perf_counter()
    report = doc.rebuild()
    wall_s = time.perf_counter() - t0
    ok = len(doc.bodies) == n_ribs and not report.errors
    print(f"  bodies={len(doc.bodies)}/{n_ribs}, errors={len(report.errors)}, wall={wall_s:.3f}s")
    return {"n_ribs": n_ribs, "bodies": len(doc.bodies), "ok": ok,
            "wall_s": round(wall_s, 3)}


def bench_cam3d_gpu() -> List[Dict]:
    """Benchmark 3D CAM drop-cutter (ball & bull nose) on CPU vs GPU (wgpu)."""
    print("\n=== 3D CAM Drop-Cutter Benchmark (CPU NumPy vs. GPU wgpu) ===")
    cases = [
        ("512x512 ball R3 res=0.25", 512, 512, 0.25, cam3d.Tool("ball", 6.0)),
        ("1024x1024 ball R4 res=0.20", 1024, 1024, 0.20, cam3d.Tool("ball", 8.0)),
        ("1024x1024 bull D10 R2 res=0.20", 1024, 1024, 0.20, cam3d.Tool("bull", 10.0, 2.0)),
    ]
    rows = []
    gpu_mod = None
    try:
        from inventcraft.core import gpu as gpu_mod
    except Exception:
        gpu_mod = None

    for label, ny, nx, res, tool in cases:
        grid = cam3d.Grid(0.0, 0.0, res, nx, ny)
        yy, xx = np.mgrid[0:ny, 0:nx]
        # Smooth dome + sinusoidal ribs height field
        H = (15.0 * np.exp(-((xx - nx / 2) ** 2 + (yy - ny / 2) ** 2)
                           / (2.0 * (nx * 0.25) ** 2))
             + 3.0 * np.sin(xx * 0.05) * np.cos(yy * 0.05))
        H = H.astype(np.float64)

        # Force CPU path
        os.environ["INVENTCRAFT_NO_GPU"] = "1"
        t0 = time.perf_counter()
        cpu_out = cam3d.cutter_field(H, grid, tool, allowance=0.0)
        cpu_s = time.perf_counter() - t0
        os.environ.pop("INVENTCRAFT_NO_GPU", None)

        gpu_s = None
        max_err = None
        speedup = None
        if gpu_mod is not None and gpu_mod.available():
            # Warmup shader compilation once
            _ = gpu_mod.cutter_field_gpu(H[:64, :64], res, tool, 0.0)
            t0 = time.perf_counter()
            gpu_out = gpu_mod.cutter_field_gpu(H, res, tool, 0.0)
            gpu_s = time.perf_counter() - t0
            max_err = float(np.max(np.abs(cpu_out - gpu_out)))
            speedup = cpu_s / gpu_s if gpu_s > 0 else 0.0

        row = {
            "case": label,
            "cells": ny * nx,
            "cpu_s": round(cpu_s, 4),
            "gpu_s": round(gpu_s, 4) if gpu_s is not None else None,
            "speedup": round(speedup, 2) if speedup is not None else None,
            "max_abs_err": round(max_err, 6) if max_err is not None else None,
        }
        rows.append(row)
        if gpu_s is not None:
            print(f"  {label:<32} | CPU: {cpu_s:>6.3f}s | GPU: {gpu_s:>6.3f}s | {speedup:>5.1f}x | max_err={max_err:.2e}")
        else:
            print(f"  {label:<32} | CPU: {cpu_s:>6.3f}s | GPU: (not implemented yet)")

    # Broad-phase AABB clash benchmark (2000 x 2000 = 4M pairs)
    if gpu_mod is not None and gpu_mod.available():
        from inventcraft.core import compute
        rng = np.random.default_rng(7)
        n_box = 2000
        lo_a = rng.uniform(0, 200, size=(n_box, 3))
        boxes_a = np.hstack([lo_a, lo_a + rng.uniform(1, 10, size=(n_box, 3))])
        lo_b = rng.uniform(0, 200, size=(n_box, 3))
        boxes_b = np.hstack([lo_b, lo_b + rng.uniform(1, 10, size=(n_box, 3))])
        os.environ["INVENTCRAFT_NO_GPU"] = "1"
        t0 = time.perf_counter()
        cpu_p = compute.aabb_overlaps(boxes_a, boxes_b, tol=0.1)
        cpu_s = time.perf_counter() - t0
        os.environ.pop("INVENTCRAFT_NO_GPU", None)
        _ = gpu_mod.aabb_overlaps_gpu(boxes_a[:64], boxes_b[:64], tol=0.1)
        t0 = time.perf_counter()
        gpu_p = gpu_mod.aabb_overlaps_gpu(boxes_a, boxes_b, tol=0.1)
        gpu_s = time.perf_counter() - t0
        sp = cpu_s / gpu_s if gpu_s > 0 else 0.0
        exact = np.array_equal(cpu_p, gpu_p)
        print(f"  {'AABB 2000x2000 (4M pairs)':<32} | CPU: {cpu_s:>6.3f}s | GPU: {gpu_s:>6.3f}s | {sp:>5.1f}x | exact={exact}")
        rows.append({
            "case": "AABB 2000x2000 (4M pairs)",
            "cells": n_box * n_box,
            "cpu_s": round(cpu_s, 4),
            "gpu_s": round(gpu_s, 4),
            "speedup": round(sp, 2),
            "exact": bool(exact),
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cores", default="1,2,4,6,8,12,16,20,22",
                        help="Comma-separated worker counts to sweep")
    parser.add_argument("--jobs", type=int, default=24,
                        help="Number of independent rebuilds per worker count")
    parser.add_argument("--ribs", type=int, default=12,
                        help="Number of independent ribs in multi-body DAG test")
    parser.add_argument("--tag", default="run",
                        help="Label for the saved JSON report")
    args = parser.parse_args()

    core_counts = [int(x) for x in args.cores.split(",") if x.strip()]
    out = {
        "tag": args.tag,
        "cpu_count": os.cpu_count(),
        "default_capacity": workers.capacity(),
        "worker_scaling": bench_worker_scaling(core_counts, n_jobs=args.jobs),
        "multibody_dag": bench_multibody_dag(n_ribs=args.ribs),
        "cam3d_gpu": bench_cam3d_gpu(),
    }
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    path = os.path.join(ROOT, "build", f"bench_parallel_{args.tag}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"\nSaved benchmark report to {path}")


if __name__ == "__main__":
    main()
