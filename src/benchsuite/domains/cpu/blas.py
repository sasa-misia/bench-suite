"""cpu.blas: dense matrix multiplication (numpy + its BLAS) in FP64 and FP32, on one thread and
on all threads: the kernel under scientific computing, DSP, simulation and CPU ML inference."""

from __future__ import annotations

import time
from functools import partial
from typing import Any

import numpy as np
from threadpoolctl import threadpool_info, threadpool_limits

from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import BenchUnsupported, Better, Metric, Outcome
from benchsuite.parameters.cpu import BLAS_MATRIX_N, BLAS_MIN_SAMPLE_S, BLAS_RUNS, BLAS_SEED

GIGA = 1e9
DTYPES = {"fp64": np.float64, "fp32": np.float32}
# (key suffix, BLAS thread limit (None = the library's default: all cores), title key)
MODES: tuple[tuple[str, int | None, Text], ...] = (
    ("1t", 1, T("cpu.blas.mode.single")),
    ("nt", None, T("cpu.blas.mode.multi")),
)


def matmul_flops(n: int) -> float:
    """Floating point operations of an n x n by n x n product (n^3 multiplies + n^3 adds)."""
    return 2.0 * n * n * n


def gflops_sample(a: np.ndarray[Any, Any], b: np.ndarray[Any, Any], min_s: float) -> float:
    """Repeat a @ b until `min_s` seconds have passed; return GFLOPS."""
    out = np.empty_like(a)
    count = 0
    start = time.perf_counter()
    elapsed = 0.0
    while elapsed < min_s:
        np.matmul(a, b, out=out)
        count += 1
        elapsed = time.perf_counter() - start
    return count * matmul_flops(a.shape[0]) / elapsed / GIGA


def _blas_info() -> list[dict[str, Any]]:
    keys = ("internal_api", "version", "num_threads", "threading_layer", "architecture")
    return [
        {k: lib.get(k) for k in keys} for lib in threadpool_info() if lib.get("user_api") == "blas"
    ]


def run(ctx: Context) -> Outcome:
    n = ctx.param(BLAS_MATRIX_N)
    min_s = ctx.param(BLAS_MIN_SAMPLE_S)
    runs = ctx.param(BLAS_RUNS)
    rng = np.random.default_rng(BLAS_SEED)
    libs = _blas_info()
    if not libs:
        # macOS: numpy may use Apple's Accelerate, whose threads cannot be limited or read.
        raise BenchUnsupported(T("cpu.blas.unsupported.no_known_blas"))
    # numpy's OpenBLAS is built for at most 24 threads on Windows (64 elsewhere): said, not hidden.
    threads = libs[0].get("num_threads")
    metrics: list[Metric] = []
    by_mode: dict[str, float] = {}
    for name, dtype in DTYPES.items():
        a = rng.standard_normal((n, n)).astype(dtype)
        b = rng.standard_normal((n, n)).astype(dtype)
        for suffix, limit, mode in MODES:
            ctx.progress(T("cpu.blas.progress.mode", dtype=name.upper(), mode=mode))
            with threadpool_limits(limits=limit, user_api="blas"):
                samples = ctx.repeat(partial(gflops_sample, a, b, min_s), runs=runs)
            key = f"{name}_{suffix}"
            metrics.append(
                Metric.of(
                    key,
                    T("cpu.blas.metric.matmul", dtype=name.upper(), mode=mode),
                    "GFLOPS",
                    Better.HIGHER,
                    samples,
                    note=T("cpu.blas.note.matrix_n", n=n)
                    if limit == 1 or threads is None or threads >= ctx.platform.logical_cpus
                    else T(
                        "cpu.blas.note.threads", n=n, used=threads, cpus=ctx.platform.logical_cpus
                    ),
                )
            )
            by_mode[key] = metrics[-1].value
    return Outcome(
        metrics=metrics,
        info={
            "workload": {"matrix_n": n, "min_sample_s": min_s, "seed": BLAS_SEED},
            "blas": libs,
            "speedup_fp64_nt": round(by_mode["fp64_nt"] / by_mode["fp64_1t"], 2),
            "speedup_fp32_nt": round(by_mode["fp32_nt"] / by_mode["fp32_1t"], 2),
        },
    )
