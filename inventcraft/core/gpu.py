"""Portable GPU compute backend using WebGPU (wgpu-py -> Vulkan/DX12/Metal).

Provides automatic GPU detection, cached WGSL compute pipelines, and CPU
fallback for data-parallel CAD/CAM workloads:
  - 3D CAM drop-cutter morphological dilation (cam3d.cutter_field)
  - Mesh / assembly AABB broad-phase overlap detection

Runs on Intel Arc (Vulkan 1.4), NVIDIA RTX (Vulkan/DX12), AMD, and Apple
Silicon with zero vendor-specific SDK dependencies.
"""

from __future__ import annotations

import os
import struct
from typing import Any, Dict, Optional, Tuple

import numpy as np

_STATE: Dict[str, Any] = {
    "checked": False,
    "available": False,
    "adapter": None,
    "device": None,
    "info": {},
    "pipelines": {},
}

_CUTTER_WGSL = """
struct Params {
    nx: u32,
    ny: u32,
    n_offsets: u32,
    allowance: f32,
};

struct Offset {
    dx: i32,
    dy: i32,
    lift: f32,
    _pad: f32,
};

@group(0) @binding(0) var<uniform> params: Params;
@group(0) @binding(1) var<storage, read> height_in: array<f32>;
@group(0) @binding(2) var<storage, read> offsets: array<Offset>;
@group(0) @binding(3) var<storage, read_write> height_out: array<f32>;

@compute @workgroup_size(16, 16, 1)
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
    let x = gid.x;
    let y = gid.y;
    if (x >= params.nx || y >= params.ny) {
        return;
    }
    var best: f32 = -1.0e30;
    let nx_i = i32(params.nx);
    let ny_i = i32(params.ny);
    let x_i = i32(x);
    let y_i = i32(y);
    for (var i: u32 = 0u; i < params.n_offsets; i = i + 1u) {
        let off = offsets[i];
        let sx = x_i + off.dx;
        let sy = y_i + off.dy;
        if (sx >= 0 && sx < nx_i && sy >= 0 && sy < ny_i) {
            let val = height_in[u32(sy) * params.nx + u32(sx)] - off.lift;
            if (val > best) {
                best = val;
            }
        }
    }
    height_out[y * params.nx + x] = best + params.allowance;
}
"""

_AABB_OVERLAP_WGSL = """
struct Params {
    na: u32,
    nb: u32,
    tol: f32,
    _pad: f32,
};

struct Box {
    min_x: f32,
    min_y: f32,
    min_z: f32,
    _p0: f32,
    max_x: f32,
    max_y: f32,
    max_z: f32,
    _p1: f32,
};

@group(0) @binding(0) var<uniform> params: Params;
@group(0) @binding(1) var<storage, read> boxes_a: array<Box>;
@group(0) @binding(2) var<storage, read> boxes_b: array<Box>;
@group(0) @binding(3) var<storage, read_write> hits: array<u32>;

@compute @workgroup_size(16, 16, 1)
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    let j = gid.y;
    if (i >= params.na || j >= params.nb) {
        return;
    }
    let a = boxes_a[i];
    let b = boxes_b[j];
    let t = params.tol;
    let overlap = (a.min_x <= b.max_x + t && a.max_x + t >= b.min_x
                && a.min_y <= b.max_y + t && a.max_y + t >= b.min_y
                && a.min_z <= b.max_z + t && a.max_z + t >= b.min_z);
    hits[i * params.nb + j] = select(0u, 1u, overlap);
}
"""


def _init() -> bool:
    if _STATE["checked"]:
        return _STATE["available"]
    _STATE["checked"] = True
    if os.environ.get("INVENTCRAFT_NO_GPU"):
        return False
    try:
        import wgpu
        adapter = wgpu.gpu.request_adapter_sync(
            power_preference="high-performance")
        if adapter is None:
            return False
        info = dict(adapter.info)
        # Skip software CPU rasterizers like llvmpipe: NumPy CPU is faster.
        if info.get("adapter_type", "").lower() == "cpu":
            return False
        device = adapter.request_device_sync()
        _STATE["adapter"] = adapter
        _STATE["device"] = device
        _STATE["info"] = info
        _STATE["available"] = True
    except Exception:
        _STATE["available"] = False
    return _STATE["available"]


def available() -> bool:
    """True when a hardware GPU compute adapter (Vulkan/DX12/Metal) is ready."""
    if os.environ.get("INVENTCRAFT_NO_GPU"):
        return False
    return _init()


def device_info() -> Dict[str, Any]:
    """Metadata for the active GPU adapter, or {} when unavailable."""
    if not available():
        return {}
    return dict(_STATE["info"])


def _get_pipeline(name: str, wgsl: str):
    pipes = _STATE["pipelines"]
    if name not in pipes:
        device = _STATE["device"]
        shader = device.create_shader_module(code=wgsl)
        pipes[name] = device.create_compute_pipeline(
            layout="auto",
            compute={"module": shader, "entry_point": "main"},
        )
    return pipes[name]


def cutter_field_gpu(H: np.ndarray, res: float, tool,
                     allowance: float = 0.0) -> np.ndarray:
    """GPU-accelerated drop-cutter morphological dilation for 3D CAM.

    Produces the same result as ``cam3d.cutter_field`` (within float32
    precision, < 1e-4 mm) while running every grid cell in parallel on GPU.
    """
    if not available():
        raise RuntimeError("GPU compute backend is not available")
    import wgpu
    from .cam3d import _offsets

    big = tool.grown(allowance)
    _k, dx, dy, lift = _offsets(big, res)
    ny, nx = H.shape
    n_offsets = len(dx)

    # Pack offsets as array<Offset> (16 bytes each: i32, i32, f32, f32)
    off_dtype = np.dtype([("dx", np.int32), ("dy", np.int32),
                          ("lift", np.float32), ("pad", np.float32)])
    off_arr = np.empty(n_offsets, dtype=off_dtype)
    off_arr["dx"] = dx.astype(np.int32)
    off_arr["dy"] = dy.astype(np.int32)
    off_arr["lift"] = lift.astype(np.float32)
    off_arr["pad"] = 0.0

    h_f32 = np.ascontiguousarray(H, dtype=np.float32)
    # Replace -inf with -1e30 so WGSL float comparisons behave identically
    h_f32 = np.where(np.isfinite(h_f32), h_f32, np.float32(-1.0e30))

    device = _STATE["device"]
    pipeline = _get_pipeline("cutter_field", _CUTTER_WGSL)

    params_bytes = struct.pack("<IIIf", nx, ny, n_offsets,
                               float(max(allowance, 0.0)))
    buf_params = device.create_buffer_with_data(
        data=params_bytes, usage=wgpu.BufferUsage.UNIFORM)
    buf_in = device.create_buffer_with_data(
        data=h_f32, usage=wgpu.BufferUsage.STORAGE)
    buf_off = device.create_buffer_with_data(
        data=off_arr, usage=wgpu.BufferUsage.STORAGE)
    buf_out = device.create_buffer(
        size=h_f32.nbytes,
        usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC)

    bind_group = device.create_bind_group(
        layout=pipeline.get_bind_group_layout(0),
        entries=[
            {"binding": 0, "resource": {"buffer": buf_params}},
            {"binding": 1, "resource": {"buffer": buf_in}},
            {"binding": 2, "resource": {"buffer": buf_off}},
            {"binding": 3, "resource": {"buffer": buf_out}},
        ],
    )

    encoder = device.create_command_encoder()
    cpass = encoder.begin_compute_pass()
    cpass.set_pipeline(pipeline)
    cpass.set_bind_group(0, bind_group)
    cpass.dispatch_workgroups((nx + 15) // 16, (ny + 15) // 16, 1)
    cpass.end()
    device.queue.submit([encoder.finish()])

    raw = device.queue.read_buffer(buf_out)
    out = np.frombuffer(raw, dtype=np.float32).reshape((ny, nx)).astype(
        np.float64)
    return np.where(out <= -1.0e29, -np.inf, out)


def aabb_overlaps_gpu(boxes_a: np.ndarray, boxes_b: np.ndarray,
                      tol: float = 0.0) -> np.ndarray:
    """Return (K, 2) int32 pairs (i, j) where AABB boxes_a[i] overlaps boxes_b[j].

    Each input has shape (N, 6) = [min_x, min_y, min_z, max_x, max_y, max_z].
    """
    na = len(boxes_a)
    nb = len(boxes_b)
    if na == 0 or nb == 0:
        return np.empty((0, 2), dtype=np.int32)
    if not available():
        raise RuntimeError("GPU compute backend is not available")
    import wgpu

    def _pack(boxes: np.ndarray) -> np.ndarray:
        arr = np.zeros((len(boxes), 8), dtype=np.float32)
        arr[:, 0:3] = boxes[:, 0:3]
        arr[:, 4:7] = boxes[:, 3:6]
        return np.ascontiguousarray(arr)

    device = _STATE["device"]
    pipeline = _get_pipeline("aabb_overlap", _AABB_OVERLAP_WGSL)
    params_bytes = struct.pack("<IIff", na, nb, float(tol), 0.0)

    buf_params = device.create_buffer_with_data(
        data=params_bytes, usage=wgpu.BufferUsage.UNIFORM)
    buf_a = device.create_buffer_with_data(
        data=_pack(boxes_a), usage=wgpu.BufferUsage.STORAGE)
    buf_b = device.create_buffer_with_data(
        data=_pack(boxes_b), usage=wgpu.BufferUsage.STORAGE)
    buf_hits = device.create_buffer(
        size=na * nb * 4,
        usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC)

    bind_group = device.create_bind_group(
        layout=pipeline.get_bind_group_layout(0),
        entries=[
            {"binding": 0, "resource": {"buffer": buf_params}},
            {"binding": 1, "resource": {"buffer": buf_a}},
            {"binding": 2, "resource": {"buffer": buf_b}},
            {"binding": 3, "resource": {"buffer": buf_hits}},
        ],
    )

    encoder = device.create_command_encoder()
    cpass = encoder.begin_compute_pass()
    cpass.set_pipeline(pipeline)
    cpass.set_bind_group(0, bind_group)
    cpass.dispatch_workgroups((na + 15) // 16, (nb + 15) // 16, 1)
    cpass.end()
    device.queue.submit([encoder.finish()])

    raw = device.queue.read_buffer(buf_hits)
    mat = np.frombuffer(raw, dtype=np.uint32).reshape((na, nb))
    ii, jj = np.nonzero(mat)
    return np.column_stack((ii.astype(np.int32), jj.astype(np.int32)))
