"""gpu.compute: FP32 FMA throughput and memory bandwidth with WebGPU compute shaders."""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.gpu.adapter import Gpu, open_gpu, timestamp_period_ns, wait_idle
from benchsuite.domains.gpu.scene import TIMESTAMP_BYTES, TIMESTAMP_FEATURE
from benchsuite.parameters.gpu import (
    BYTES_PER_F32,
    BYTES_PER_MB,
    BYTES_PER_VEC4,
    COMPUTE_RUNS,
    COMPUTE_TARGET_S,
    COPY_BUFFER_MB,
    COPY_CHECK_MB,
    COPY_CHECK_SLICES,
    F32_EXACT_INTEGERS,
    FLOP_PER_FMA,
    FMA_CHAINS,
    FMA_DECAY_KINDS,
    FMA_DECAY_STEP,
    FMA_ITERS,
    FMA_LANES,
    FMA_RESULT_RTOL,
    FMA_WORKGROUPS,
    MAX_WORKGROUPS_PER_DIM,
    MS_PER_S,
    NS_PER_MS,
    TIMING_CHECK_TOL,
    WORKGROUP_SIZE,
)

GIGA = 1e9

FMA_WGSL = """
@group(0) @binding(0) var<storage, read_write> out: array<vec4<f32>>;
@compute @workgroup_size({wg})
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {{
    // The rates depend on the invocation id and the chain, so the compiler can neither fold
    // nor merge the chains; the recurrence contracts, so the CPU can check the result.
    let k = f32(gid.x % {kinds}u + 1u);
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


class WrongResult(Exception):
    """The GPU returned values that differ from the CPU reference: the timing is not trusted."""


def fma_starts() -> np.ndarray:
    """Start value of every chain and lane, shape (FMA_CHAINS, FMA_LANES): c + 1 + lane / 4."""
    chains = np.arange(FMA_CHAINS, dtype=np.float64)[:, None]
    lanes = np.arange(FMA_LANES, dtype=np.float64)[None, :]
    return chains + 1.0 + lanes / FMA_LANES


def fma_shader() -> str:
    """FMA_CHAINS independent vec4 chains; every loop iteration does one FMA per chain."""
    nl = "\n"
    step = repr(FMA_DECAY_STEP)
    init = nl.join(
        f"    let a{c} = vec4<f32>(1.0 - (k + {c}.0) * {step});{nl}"
        f"    let b{c} = vec4<f32>(1.0) - a{c};{nl}"
        f"    var x{c} = vec4<f32>({', '.join(f'{v:.2f}' for v in row)});"
        for c, row in enumerate(fma_starts())
    )
    body = nl.join(f"        x{c} = fma(x{c}, a{c}, b{c});" for c in range(FMA_CHAINS))
    total = " + ".join(f"x{c}" for c in range(FMA_CHAINS))
    return FMA_WGSL.format(
        wg=WORKGROUP_SIZE, kinds=FMA_DECAY_KINDS, init=init, iters=FMA_ITERS, body=body, sum=total
    )


def fma_rates(invocations: int) -> np.ndarray:
    """a of every invocation, chain and lane, shape (invocations, FMA_CHAINS, FMA_LANES); the
    lanes of a chain share it (a rate per lane costs registers and halved GFLOPS on Iris Xe)."""
    k = (np.arange(invocations) % FMA_DECAY_KINDS + 1).astype(np.float64)[:, None, None]
    chain = np.arange(FMA_CHAINS, dtype=np.float64)[None, :, None]
    lanes = np.zeros((1, 1, FMA_LANES))
    return 1.0 - (k + chain + lanes) * FMA_DECAY_STEP


def fma_expected(invocations: int, iters: int = FMA_ITERS) -> np.ndarray:
    """What the shader writes, shape (invocations, FMA_LANES): the closed form of every chain,
    x_n = a^n (x_0 - 1) + 1, summed over the chains (float64; a and 1 - a are exact in f32)."""
    x_n = fma_rates(invocations) ** iters * (fma_starts()[None] - 1.0) + 1.0
    return x_n.sum(axis=1)


def relative_error(got: np.ndarray, expected: np.ndarray) -> float:
    """Largest relative difference; infinite when the GPU wrote a non-finite value."""
    if not np.all(np.isfinite(got)):
        return math.inf
    return float(np.max(np.abs(got - expected) / np.abs(expected)))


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


def _gpu_time_s(
    gpu: Gpu, pipeline: Any, bind: Any, dims: tuple[int, int], repeats: int, period_ns: float
) -> tuple[float, float]:
    """Wall time and GPU time (timestamps from the start of the first dispatch to the end of
    the last) of one submission like the timed ones."""
    wgpu, dev = gpu.wgpu, gpu.device
    queries = dev.create_query_set(type="timestamp", count=2)
    resolved = dev.create_buffer(
        size=2 * TIMESTAMP_BYTES, usage=wgpu.BufferUsage.QUERY_RESOLVE | wgpu.BufferUsage.COPY_SRC
    )
    enc = dev.create_command_encoder()
    for i in range(repeats):
        writes: dict[str, Any] = {"query_set": queries}
        if i == 0:
            writes["beginning_of_pass_write_index"] = 0
        if i == repeats - 1:
            writes["end_of_pass_write_index"] = 1
        # a pass between the first and the last writes no timestamp
        cpass = enc.begin_compute_pass(timestamp_writes=writes if len(writes) > 1 else None)
        cpass.set_pipeline(pipeline)
        cpass.set_bind_group(0, bind)
        cpass.dispatch_workgroups(dims[0], dims[1], 1)
        cpass.end()
    enc.resolve_query_set(queries, 0, 2, resolved, 0)
    t0 = time.perf_counter()
    dev.queue.submit([enc.finish()])
    wait_idle(gpu)
    wall = time.perf_counter() - t0
    ticks = np.frombuffer(dev.queue.read_buffer(resolved), dtype=np.uint64).astype(np.int64)
    return wall, float(ticks[1] - ticks[0]) * period_ns / NS_PER_MS / MS_PER_S


def check_timing(
    gpu: Gpu, pipeline: Any, bind: Any, dims: tuple[int, int], repeats: int
) -> dict[str, Any]:
    """Wall and GPU time of one more submission; raises WrongResult when the GPU worked longer
    than the wall clock measured. Without timestamps the check is recorded as not done."""
    period = timestamp_period_ns(gpu) if TIMESTAMP_FEATURE in gpu.info["features_granted"] else None
    if period is None:
        return {"timing_checked": False}
    wall, gpu_s = _gpu_time_s(gpu, pipeline, bind, dims, repeats, period)
    if not 0 < gpu_s <= wall * (1 + TIMING_CHECK_TOL):
        raise WrongResult(
            T("gpu.compute.fail.timing", gpu_ms=gpu_s * MS_PER_S, wall_ms=wall * MS_PER_S)
        )
    return {"timing_checked": True, "wall_s": wall, "gpu_s": gpu_s}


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


def check_fma(gpu: Gpu, out: Any, invocations: int) -> float:
    """Relative error of what the last dispatch wrote; raises WrongResult above the tolerance."""
    got = np.frombuffer(gpu.device.queue.read_buffer(out), dtype=np.float32)
    error = relative_error(got.reshape(invocations, FMA_LANES), fma_expected(invocations))
    if not error <= FMA_RESULT_RTOL:
        raise WrongResult(T("gpu.compute.fail.wrong_fma", error=error, tol=FMA_RESULT_RTOL))
    return error


def measure_fma(ctx: Context, gpu: Gpu) -> tuple[list[float], dict[str, Any]]:
    """GFLOPS samples and what was checked after the timed runs (result, then timing)."""
    wgpu = gpu.wgpu
    invocations = FMA_WORKGROUPS * WORKGROUP_SIZE
    out = gpu.device.create_buffer(
        size=invocations * BYTES_PER_VEC4,
        usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC,
    )
    module = gpu.device.create_shader_module(code=fma_shader())
    pipeline = gpu.device.create_compute_pipeline(
        layout="auto", compute={"module": module, "entry_point": "main"}
    )
    bind = _bind(gpu, pipeline, [out])
    dims = grid(FMA_WORKGROUPS)
    reps = _repeats_for_target(gpu, pipeline, bind, dims)
    flops = fma_flops_per_dispatch() * reps
    samples = ctx.repeat(
        lambda: flops / _timed(gpu, pipeline, bind, dims, reps) / GIGA,
        runs=ctx.param(COMPUTE_RUNS),
        warmup=1,
    )
    error = check_fma(gpu, out, invocations)
    return samples, {"relative_error": error, **check_timing(gpu, pipeline, bind, dims, reps)}


def copy_pattern(first: int, count: int) -> np.ndarray:
    """The float32 values the source buffer holds at indices first..first+count: the index
    modulo 2^24, exact in float32 and never NaN (a NaN could change bits when copied)."""
    return (np.arange(first, first + count, dtype=np.int64) % F32_EXACT_INTEGERS).astype(np.float32)


def check_slices(size: int) -> list[tuple[int, int]]:
    """(first float, count) of the slices checked: start, middle and end of the buffer."""
    count = min(COPY_CHECK_MB * BYTES_PER_MB, size) // BYTES_PER_F32
    last = size // BYTES_PER_F32 - count
    return sorted(
        {(last * i // max(1, COPY_CHECK_SLICES - 1), count) for i in range(COPY_CHECK_SLICES)}
    )


def fill_source(gpu: Gpu, src: Any, size: int) -> None:
    """Write the pattern in chunks, so the host never holds the whole buffer."""
    # floats per write, whole vec4s
    chunk = COPY_CHECK_MB * BYTES_PER_MB // BYTES_PER_VEC4 * BYTES_PER_VEC4 // BYTES_PER_F32
    floats = size // BYTES_PER_F32
    for first in range(0, floats, chunk):
        data = copy_pattern(first, min(chunk, floats - first))
        gpu.device.queue.write_buffer(src, first * BYTES_PER_F32, data.tobytes())


def check_copy(gpu: Gpu, dst: Any, size: int) -> None:
    """Raises WrongResult when a checked slice of the destination differs from the source."""
    for first, count in check_slices(size):
        raw = gpu.device.queue.read_buffer(dst, first * BYTES_PER_F32, count * BYTES_PER_F32)
        got = np.frombuffer(raw, np.float32)
        wrong = int(np.count_nonzero(got != copy_pattern(first, count)))
        if wrong:
            raise WrongResult(T("gpu.compute.fail.wrong_copy", wrong=wrong, checked=count))


def measure_copy(ctx: Context, gpu: Gpu, size: int) -> tuple[list[float], dict[str, Any]]:
    """GB/s samples and what was checked after the timed runs (slices, then timing)."""
    wgpu = gpu.wgpu
    src = gpu.device.create_buffer(
        size=size, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_DST
    )
    dst = gpu.device.create_buffer(
        size=size, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC
    )
    fill_source(gpu, src, size)
    module = gpu.device.create_shader_module(code=COPY_WGSL.format(wg=WORKGROUP_SIZE))
    pipeline = gpu.device.create_compute_pipeline(
        layout="auto", compute={"module": module, "entry_point": "main"}
    )
    bind = _bind(gpu, pipeline, [src, dst])
    dims = grid(math.ceil(size / BYTES_PER_VEC4 / WORKGROUP_SIZE))
    reps = _repeats_for_target(gpu, pipeline, bind, dims)
    moved = 2 * size * reps
    samples = ctx.repeat(
        lambda: moved / _timed(gpu, pipeline, bind, dims, reps) / GIGA,
        runs=ctx.param(COMPUTE_RUNS),
        warmup=1,
    )
    check_copy(gpu, dst, size)
    return samples, {"slices": check_slices(size), **check_timing(gpu, pipeline, bind, dims, reps)}


def _wrong(exc: WrongResult) -> Finding:
    return Finding(
        id="gpu.compute_wrong_result",
        severity=Severity.WARNING,
        area="gpu",
        message=exc.args[0],
        recommendation=T("gpu.compute.finding.wrong.recommendation"),
        source=T("gpu.compute.finding.wrong.source"),
    )


def run(ctx: Context) -> Outcome:
    """Both measures run; one whose check fails is left out with a finding saying why, and
    the benchmark fails only when neither is valid."""
    want = ctx.param(COPY_BUFFER_MB) * BYTES_PER_MB
    gpu = open_gpu(
        ctx.platform.os,
        {"max-buffer-size": want, "max-storage-buffer-binding-size": want},
        features=(TIMESTAMP_FEATURE,),
        choice=ctx.gpu,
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
    backend = gpu.info["adapter"].get("backend_type", "?")
    metrics: list[Metric] = []
    findings: list[Finding] = []
    checked: dict[str, Any] = {"fma_tolerance": FMA_RESULT_RTOL}
    try:
        gflops, checked["fma"] = measure_fma(ctx, gpu)
        metrics.append(
            Metric.of(
                "fp32_fma_gflops",
                T("gpu.compute.metric.fp32_fma_gflops"),
                "GFLOPS",
                Better.HIGHER,
                gflops,
                T("gpu.compute.note.fma", backend=backend, chains=FMA_CHAINS),
            )
        )
    except WrongResult as exc:
        findings.append(_wrong(exc))
    try:
        bandwidth, checked["copy"] = measure_copy(ctx, gpu, size)
        metrics.append(
            Metric.of(
                "copy_bandwidth_gbs",
                T("gpu.compute.metric.copy_bandwidth_gbs"),
                "GB/s",
                Better.HIGHER,
                bandwidth,
                T("gpu.compute.note.copy", backend=backend, size_mb=size / BYTES_PER_MB),
            )
        )
    except WrongResult as exc:
        findings.append(_wrong(exc))
    if not metrics:
        raise WrongResult(findings[0].message)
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
            # 0.2.4: per-chain contracting FMA kernel, and a copy source holding a pattern
            # (zeros before; compressing GPUs may copy zeros faster)
            "kernels": "checked-v2",
        },
        "checked": checked,
    }
    return Outcome(metrics=metrics, info=info, findings=findings)
