"""gpu.compute: FP32 FMA throughput and memory bandwidth with WebGPU compute shaders."""

from __future__ import annotations

import math
import time
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.domains.gpu.adapter import Gpu, open_gpu, wait_idle
from benchsuite.parameters.gpu import (
    BYTES_PER_MB,
    BYTES_PER_VEC4,
    COMPUTE_RUNS,
    COMPUTE_TARGET_S,
    COPY_BUFFER_MB,
    FLOP_PER_FMA,
    FMA_CHAINS,
    FMA_ITERS,
    FMA_LANES,
    FMA_WORKGROUPS,
    MAX_WORKGROUPS_PER_DIM,
    WORKGROUP_SIZE,
)

GIGA = 1e9

FMA_WGSL = """
@group(0) @binding(0) var<storage, read_write> out: array<vec4<f32>>;
@compute @workgroup_size({wg})
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {{
    // Seeds depend on the invocation id, so the compiler cannot fold the chains (clpeak style:
    // x = fma(y, x, y); y = fma(x, y, x) on independent pairs).
    let seed = f32(gid.x) * 1.0e-7;
{init}
    for (var i = 0u; i < {iters}u; i = i + 1u) {{
{body}
    }}
    out[gid.x] = {sum};
}}
"""

COPY_WGSL = """
@group(0) @binding(0) var<storage, read> src: array<vec4<f32>>;
@group(0) @binding(1) var<storage, read_write> dst: array<vec4<f32>>;
@compute @workgroup_size({wg})
fn main(@builtin(global_invocation_id) gid: vec3<u32>,
        @builtin(num_workgroups) nwg: vec3<u32>) {{
    let i = gid.x + gid.y * nwg.x * {wg}u;
    if (i < arrayLength(&dst)) {{ dst[i] = src[i]; }}
}}
"""


def fma_shader() -> str:
    """FMA_CHAINS vec4 variables in pairs; every loop iteration does one FMA per variable."""
    pairs = FMA_CHAINS // 2
    nl = "\n"
    init = nl.join(
        f"    var x{c} = vec4<f32>(seed + {c}.0);{nl}    var y{c} = vec4<f32>(seed - {c}.0);"
        for c in range(pairs)
    )
    body = nl.join(
        f"        x{c} = fma(y{c}, x{c}, y{c});{nl}        y{c} = fma(x{c}, y{c}, x{c});"
        for c in range(pairs)
    )
    total = " + ".join(f"x{c} + y{c}" for c in range(pairs))
    return FMA_WGSL.format(wg=WORKGROUP_SIZE, init=init, iters=FMA_ITERS, body=body, sum=total)


def fma_flops_per_dispatch() -> float:
    invocations = FMA_WORKGROUPS * WORKGROUP_SIZE
    return float(invocations * FMA_ITERS * FMA_CHAINS * FMA_LANES * FLOP_PER_FMA)


def grid(workgroups: int) -> tuple[int, int]:
    """2-D dispatch for more workgroups than one dimension allows."""
    y = math.ceil(workgroups / MAX_WORKGROUPS_PER_DIM)
    return math.ceil(workgroups / y), y


def _timed(gpu: Gpu, pipeline: Any, bind: Any, dims: tuple[int, int], repeats: int) -> float:
    enc = gpu.device.create_command_encoder()
    for _ in range(repeats):
        cpass = enc.begin_compute_pass()
        cpass.set_pipeline(pipeline)
        cpass.set_bind_group(0, bind)
        cpass.dispatch_workgroups(dims[0], dims[1], 1)
        cpass.end()
    t0 = time.perf_counter()
    gpu.device.queue.submit([enc.finish()])
    wait_idle(gpu)
    return time.perf_counter() - t0


def _repeats_for_target(gpu: Gpu, pipeline: Any, bind: Any, dims: tuple[int, int]) -> int:
    _timed(gpu, pipeline, bind, dims, 1)  # shader compilation, clocks ramp
    one = _timed(gpu, pipeline, bind, dims, 1)
    return max(1, math.ceil(COMPUTE_TARGET_S / one))


def _bind(gpu: Gpu, pipeline: Any, buffers: list[Any]) -> Any:
    entries = [
        {"binding": i, "resource": {"buffer": b, "offset": 0, "size": b.size}}
        for i, b in enumerate(buffers)
    ]
    return gpu.device.create_bind_group(layout=pipeline.get_bind_group_layout(0), entries=entries)


def measure_fma(ctx: Context, gpu: Gpu) -> list[float]:
    wgpu = gpu.wgpu
    out = gpu.device.create_buffer(
        size=FMA_WORKGROUPS * WORKGROUP_SIZE * BYTES_PER_VEC4, usage=wgpu.BufferUsage.STORAGE
    )
    module = gpu.device.create_shader_module(code=fma_shader())
    pipeline = gpu.device.create_compute_pipeline(
        layout="auto", compute={"module": module, "entry_point": "main"}
    )
    bind = _bind(gpu, pipeline, [out])
    dims = grid(FMA_WORKGROUPS)
    reps = _repeats_for_target(gpu, pipeline, bind, dims)
    flops = fma_flops_per_dispatch() * reps
    return ctx.repeat(
        lambda: flops / _timed(gpu, pipeline, bind, dims, reps) / GIGA,
        runs=ctx.param(COMPUTE_RUNS),
        warmup=1,
    )


def measure_copy(ctx: Context, gpu: Gpu, size: int) -> list[float]:
    wgpu = gpu.wgpu
    usage = wgpu.BufferUsage.STORAGE
    src = gpu.device.create_buffer(size=size, usage=usage)
    dst = gpu.device.create_buffer(size=size, usage=usage)
    module = gpu.device.create_shader_module(code=COPY_WGSL.format(wg=WORKGROUP_SIZE))
    pipeline = gpu.device.create_compute_pipeline(
        layout="auto", compute={"module": module, "entry_point": "main"}
    )
    bind = _bind(gpu, pipeline, [src, dst])
    dims = grid(math.ceil(size / BYTES_PER_VEC4 / WORKGROUP_SIZE))
    reps = _repeats_for_target(gpu, pipeline, bind, dims)
    moved = 2 * size * reps
    return ctx.repeat(
        lambda: moved / _timed(gpu, pipeline, bind, dims, reps) / GIGA,
        runs=ctx.param(COMPUTE_RUNS),
        warmup=1,
    )


def run(ctx: Context) -> Outcome:
    want = ctx.param(COPY_BUFFER_MB) * BYTES_PER_MB
    gpu = open_gpu(
        ctx.platform.os, {"max-buffer-size": want, "max-storage-buffer-binding-size": want}
    )
    granted = min(
        gpu.device.limits["max-buffer-size"], gpu.device.limits["max-storage-buffer-binding-size"]
    )
    size = min(want, granted) // BYTES_PER_VEC4 * BYTES_PER_VEC4
    ctx.progress(
        T(
            "gpu.compute.progress.device",
            device=str(gpu.info["adapter"].get("device")),
            backend=str(gpu.info["adapter"].get("backend_type")),
        )
    )
    gflops = measure_fma(ctx, gpu)
    bandwidth = measure_copy(ctx, gpu, size)
    backend = gpu.info["adapter"].get("backend_type", "?")
    metrics = [
        Metric.of(
            "fp32_fma_gflops",
            T("gpu.compute.metric.fp32_fma_gflops"),
            "GFLOPS",
            Better.HIGHER,
            gflops,
            T("gpu.compute.note.fma", backend=backend, chains=FMA_CHAINS),
        ),
        Metric.of(
            "copy_bandwidth_gbs",
            T("gpu.compute.metric.copy_bandwidth_gbs"),
            "GB/s",
            Better.HIGHER,
            bandwidth,
            T("gpu.compute.note.copy", backend=backend, size_mb=size / BYTES_PER_MB),
        ),
    ]
    info = {
        **gpu.info,
        "copy_buffer_bytes": size,
        "workload": {
            "fma_iters": FMA_ITERS,
            "fma_chains": FMA_CHAINS,
            "fma_workgroups": FMA_WORKGROUPS,
            "workgroup_size": WORKGROUP_SIZE,
            "copy_buffer_bytes": size,
            "target_s": COMPUTE_TARGET_S,
            "runs": ctx.param(COMPUTE_RUNS),
        },
    }
    return Outcome(metrics=metrics, info=info)
