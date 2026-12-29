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


def independent_body_branches(
        doc, limit: int) -> Optional[Tuple[List[List[int]], Set[int]]]:
    """Partition the parallelizable prefix of ``doc.features[:limit]`` into
    independent multi-body branches.

    Scans from feature 0 until the first feature that requires full-model
    context (e.g. a face-referenced work plane, face-mounted sketch, fillet,
    shell, work axis/point, or code/import feature).  Any independent heavy
    body branches before that barrier are returned as ``(branches, covered)``
    so they can rebuild concurrently in worker processes, while the serial
    tail runs afterward on top of the merged bodies.
    """
    from .features import (
        CodeFeature, CombineFeature, ExtrudeFeature, ImportFeature,
        LoftFeature, NEW_BODY, RevolveFeature, SketchFeature, SweepFeature,
        UCSFeature, WorkAxisFeature, WorkPlaneFeature, WorkPointFeature,
    )

    feats = doc.features[:limit]
    # Branch workers return solids, not the result of the compatibility
    # comparison or its warnings. Keep those steps on the normal build path.
    if any(isinstance(f, ExtrudeFeature) and (f.thin or f.fit not in ("0", ""))
           for f in feats):
        return None
    if len(feats) < 4:
        return None
    from .surfacefeatures import any_surface
    if any_surface(feats):
        return None                     # a branch hands back solids alone

    # Find the longest prefix free of full-model serial barriers.
    prefix: List[Any] = []
    # Disjoint-set union over feature IDs in the prefix
    parent: Dict[int, int] = {}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    by_id: Dict[int, Any] = {}
    plane_by_name: Dict[str, int] = {}
    body_owner: Dict[str, int] = {}
    last_body_fid: Optional[int] = None
    body_counter = 0

    for f in feats:
        if f.suppressed:
            continue
        if getattr(f, "suppress_if", ""):
            break
        if isinstance(f, (CodeFeature, ImportFeature)) \
                or f.type_name == "derive":
            break
        if isinstance(f, WorkPlaneFeature):
            if getattr(f, "face_ref", None) is not None:
                break
            parent[f.id] = f.id
            by_id[f.id] = f
            prefix.append(f)
            plane_by_name[f.name] = f.id
            continue
        if f.type_name == "sketch3d" or isinstance(
                f, (WorkAxisFeature, WorkPointFeature, UCSFeature)):
            break
        if isinstance(f, SketchFeature):
            pref = getattr(f, "plane_ref", None)
            if pref is not None and not isinstance(pref, str):
                # Sketch on a 3D body face -> serial barrier
                break
            # Do NOT union sketches with shared WorkPlaneFeatures: work planes
            # are read-only datum frames and are included in every branch.
            parent[f.id] = f.id
            by_id[f.id] = f
            prefix.append(f)
            continue

        # Check for 3D face/edge refs or unresolved body references BEFORE
        # mutating DSU state so breaking cleanly leaves the prefix intact.
        op = getattr(f, "operation", None)
        if isinstance(f, CombineFeature):
            base = getattr(f, "base", "")
            tools = list(getattr(f, "tools", ()) or ())
            if not base or base not in body_owner or any(
                    t not in body_owner for t in tools):
                break
        elif op != NEW_BODY:
            solids = list(getattr(f, "solids", ()) or ())
            if solids:
                if any(sname not in body_owner for sname in solids):
                    break
            elif last_body_fid is None:
                break
            if any(getattr(f, attr, None)
                   for attr in ("edge_refs", "face_refs", "to_ref",
                                "from_ref")):
                break

        parent[f.id] = f.id
        by_id[f.id] = f
        prefix.append(f)

        # Solid/feature dependencies via depends_on()
        for dep in f.depends_on():
            if dep in by_id:
                union(f.id, dep)

        # Named body ownership & references
        if isinstance(f, CombineFeature):
            base = getattr(f, "base", "")
            tools = list(getattr(f, "tools", ()) or ())
            union(f.id, body_owner[base])
            for t in tools:
                union(f.id, body_owner[t])
            last_body_fid = f.id
        elif op == NEW_BODY:
            body_counter += 1
            bname = getattr(f, "body_name", "") or f"Solid{body_counter}"
            body_owner[bname] = f.id
            last_body_fid = f.id
        else:
            solids = list(getattr(f, "solids", ()) or ())
            if solids:
                for sname in solids:
                    union(f.id, body_owner[sname])
            else:
                union(f.id, last_body_fid)

    if len(prefix) < 4:
        return None

    # Group features by connected component in original tree order
    groups: Dict[int, List[int]] = {}
    for f in prefix:
        root = find(f.id)
        groups.setdefault(root, []).append(f.id)

    heavy_types = (LoftFeature, CombineFeature, SweepFeature)
    solid_types = (LoftFeature, CombineFeature, SweepFeature,
                   ExtrudeFeature, RevolveFeature)

    # Keep only components that actually build solids; attach lone planes/sketches
    # to the serial pass (they are tiny and fast).
    solid_branches: List[List[int]] = []
    heavy_branches = 0
    total_solid_feats = 0
    for fids in groups.values():
        has_solid = any(isinstance(by_id[i], solid_types) for i in fids)
        if not has_solid:
            continue
        solid_branches.append(fids)
        total_solid_feats += sum(1 for i in fids
                                 if isinstance(by_id[i], solid_types))
        if any(isinstance(by_id[i], heavy_types) for i in fids):
            heavy_branches += 1

    # Worth parallelizing only when >=2 independent branches exist and the
    # work justifies worker IPC (either >=2 heavy loft/combine/sweep branches
    # or >=6 solid features across branches).
    if len(solid_branches) < 2:
        return None
    if heavy_branches < 2 and total_solid_feats < 6:
        return None

    covered = {fid for branch in solid_branches for fid in branch}
    return solid_branches, covered


def rebuild_branches_parallel(doc, ctx, branches: List[List[int]],
                              report, wait=None) -> bool:
    """Execute independent body branches concurrently on ``workers.pool()``.

    Merges the resulting bodies into ``ctx.bodies`` in deterministic original
    order and populates ``ctx.planes`` / ``ctx.sketches`` locally so downstream
    code sees an identical ``BuildContext``.  When ``wait`` is provided (e.g.
    the GUI's responsive wait loop), collects futures without freezing the UI.
    """
    from OCP.BinTools import BinTools
    from OCP.TopoDS import TopoDS_Iterator, TopoDS_Shape
    from .features import Body, SketchFeature, WorkPlaneFeature

    helpers = workers.pool()
    if helpers is None:
        return False

    # Ensure all needed workers are ready before submitting so the heaviest
    # branches fan out 1-to-1 across distinct workers instead of sharing 2.
    need = min(len(branches), workers.capacity())
    helpers.start(need)
    if helpers.ready < need:
        helpers.wait_ready(timeout=30)

    by_id = {f.id: f for f in doc.features}
    full = doc.to_dict()
    base_doc = {
        "units": full.get("units", "mm"),
        "parameters": full.get("parameters", {}),
        "material": full.get("material", "Steel"),
    }

    # Include any work planes referenced by name in each branch (excluding
    # face-referenced planes from the serial tail) so sketches resolve
    # identically inside the worker.
    all_workplanes = [
        f for f in doc.features
        if isinstance(f, WorkPlaneFeature)
        and getattr(f, "face_ref", None) is None
    ]

    # Submit heaviest branches first (longest-first scheduling) while keeping
    # original index to restore deterministic body order.
    indexed = list(enumerate(branches))
    indexed.sort(key=lambda pair: -len(pair[1]))
    futures = []
    for idx, fids in indexed:
        fid_set = set(fids)
        extra_wps = [wp.id for wp in all_workplanes if wp.id not in fid_set]
        ordered = [f.to_dict() for f in doc.features
                   if f.id in fid_set or f.id in extra_wps]
        sub = dict(base_doc, features=ordered)
        futures.append((idx, fids, helpers.submit(
            "build_branch", data=sub, path=doc.path or "")))

    # Restore original branch order before merging bodies into ctx.bodies
    futures.sort(key=lambda item: item[0])

    # Populate planes locally and register sketches in ctx without re-solving
    # every sketch on the main thread (workers already solved them).
    for branch in branches:
        for fid in branch:
            feat = by_id[fid]
            if isinstance(feat, WorkPlaneFeature):
                try:
                    feat.build(ctx)
                except Exception:
                    pass
            elif isinstance(feat, SketchFeature):
                ctx.sketches[fid] = feat.sketch

    # Collect results in deterministic original branch order
    results = []
    try:
        for idx, fids, fut in futures:
            ans = (wait(fut) if wait is not None else fut.result(timeout=300))
            results.append((idx, fids, ans))
    except Exception:
        return False

    for _idx, _fids, ans in results:
        for err_fid, err_msg in ans.get("errors", ()):
            if err_fid in by_id:
                by_id[err_fid].error = err_msg
            report.errors.append((err_fid, err_msg))
        pack = ans.get("pack", "")
        bodies_meta = ans.get("bodies", ())
        if not pack or not bodies_meta:
            continue
        try:
            comp = TopoDS_Shape()
            BinTools.Read_s(comp, pack)
            it = TopoDS_Iterator(comp)
            shapes = []
            while it.More():
                shapes.append(it.Value())
                it.Next()
            for meta, shape in zip(bodies_meta, shapes):
                ctx.bodies.append(Body(
                    name=meta["name"], shape=shape,
                    made=int(meta.get("made", 0))))
        finally:
            try:
                os.remove(pack)
            except OSError:
                pass

    try:
        ctx.settle()
    except Exception:
        pass
    return True
