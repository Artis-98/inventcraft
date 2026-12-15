"""Hybrid compute dispatcher: routes tasks across In-Process CPU, Local CPU
Worker Pool, and GPU Compute (wgpu-py) with deterministic fallbacks.

Also provides DAG dependency grouping for multi-body part feature trees so
independent branches can be identified and scheduled across CPU workers.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from . import gpu, workers


@dataclass(frozen=True)
class HardwareProfile:
    cpu_cores: int
    ram_gb: float
    worker_capacity: int
    gpu_available: bool
    gpu_name: str
    gpu_backend: str


def hardware_profile() -> HardwareProfile:
    info = gpu.device_info()
    return HardwareProfile(
        cpu_cores=os.cpu_count() or 1,
        ram_gb=round(workers._memory_gb(), 1),
        worker_capacity=workers.capacity(),
        gpu_available=bool(info),
        gpu_name=str(info.get("device", "")),
        gpu_backend=str(info.get("backend_type", "")),
    )


def choose_backend(compute_class: str, work_units: int = 0) -> str:
    """Choose 'gpu', 'pool', or 'cpu' for a given workload class & size.

    * ``CAM_HEIGHTFIELD`` / ``MESH_NUMERIC``: GPU when hardware adapter is
      ready and work_units clears the transfer threshold; else CPU.
    * ``BREP_PARALLEL`` / ``BATCH_SWEEP``: Local CPU worker pool when enabled
      and work_units >= 2; else in-process CPU.
    * ``BREP_SERIAL``: Always in-process CPU (OCCT internal threads only).
    """
    if compute_class == "CAM_HEIGHTFIELD":
        if gpu.available() and work_units >= 1_500_000:
            return "gpu"
        return "cpu"
    if compute_class == "MESH_NUMERIC":
        # Vectorized NumPy beats GPU readback below ~20M pairs on integrated
        # GPUs; only offload very large dense pair matrices to GPU.
        if gpu.available() and work_units >= 20_000_000:
            return "gpu"
        return "cpu"
    if compute_class in ("BREP_PARALLEL", "BATCH_SWEEP"):
        if workers.ENABLED and workers.capacity() >= 2 and work_units >= 2:
            return "pool"
        return "cpu"
    return "cpu"


def dag_levels(features: Sequence[Any]) -> List[List[int]]:
    """Partition feature IDs into topological DAG levels.

    Features in the same level have all their explicit ``depends_on()``
    satisfied by earlier levels and do not mutate an existing body
    (i.e. sketches, work planes, or ``NEW_BODY`` features), so they are
    candidates for parallel execution while preserving deterministic order.
    """
    from .features import NEW_BODY, SketchFeature, WorkPlaneFeature

    by_id = {f.id: f for f in features}
    order = [f.id for f in features]
    levels: List[List[int]] = []
    done: Set[int] = set()
    remaining = list(order)

    while remaining:
        wave: List[int] = []
        serial_barrier = False
        for fid in remaining:
            feat = by_id[fid]
            deps = [d for d in feat.depends_on() if d in by_id]
            if any(d not in done for d in deps):
                continue
            is_independent = (
                isinstance(feat, (SketchFeature, WorkPlaneFeature))
                or getattr(feat, "operation", None) == NEW_BODY
            )
            if is_independent and not serial_barrier:
                wave.append(fid)
            else:
                if not wave:
                    # Serial mutation (JOIN/CUT/Fillet/Combine): runs alone
                    wave.append(fid)
                serial_barrier = True
                break
        if not wave:
            # Fallback if a cycle or unknown dep exists: take next in order
            wave.append(remaining[0])
        levels.append(wave)
        done.update(wave)
        remaining = [fid for fid in remaining if fid not in done]
    return levels


def aabb_overlaps(boxes_a: np.ndarray, boxes_b: np.ndarray,
                  tol: float = 0.0) -> np.ndarray:
    """Broad-phase AABB overlap pairs, automatically routed to GPU or CPU."""
    na, nb = len(boxes_a), len(boxes_b)
    if na == 0 or nb == 0:
        return np.empty((0, 2), dtype=np.int32)
    if choose_backend("MESH_NUMERIC", na * nb) == "gpu":
        try:
            return gpu.aabb_overlaps_gpu(boxes_a, boxes_b, tol=tol)
        except Exception:
            pass
    # Vectorized NumPy CPU fallback
    a = np.asarray(boxes_a, dtype=np.float64)
    b = np.asarray(boxes_b, dtype=np.float64)
    overlap = (
        (a[:, None, 0] <= b[None, :, 3] + tol)
        & (a[:, None, 3] + tol >= b[None, :, 0])
        & (a[:, None, 1] <= b[None, :, 4] + tol)
        & (a[:, None, 4] + tol >= b[None, :, 1])
        & (a[:, None, 2] <= b[None, :, 5] + tol)
        & (a[:, None, 5] + tol >= b[None, :, 2])
    )
    ii, jj = np.nonzero(overlap)
    return np.column_stack((ii.astype(np.int32), jj.astype(np.int32)))
