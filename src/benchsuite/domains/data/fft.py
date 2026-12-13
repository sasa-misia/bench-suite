"""data.fft: numpy FFT on a long 1D complex signal and on a 2D image-sized array."""

from __future__ import annotations

import math
import time
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.parameters.data import (
    DATA_SEED,
    FFT_1D_LOG2,
    FFT_2D_SIDE,
    FFT_FLOPS_PER_NLOGN,
    FFT_REPS,
    FFT_RUNS,
)

MS_PER_S = 1000.0
FLOPS_PER_GFLOP = 1e9


def fft_gflops(points: int, seconds: float) -> float:
    """GFLOPS of a complex FFT of `points` total points by the 5 N log2(N) convention."""
    if points < 2 or seconds <= 0:
        raise ValueError("need >= 2 points and a positive time")
    return FFT_FLOPS_PER_NLOGN * points * math.log2(points) / seconds / FLOPS_PER_GFLOP


def _time_per_transform(transform: Any, data: Any, reps: int) -> float:
    start = time.perf_counter()
    for _ in range(reps):
        transform(data)
    return (time.perf_counter() - start) / reps


def run(ctx: Context) -> Outcome:
    import numpy as np  # noqa: PLC0415

    rng = np.random.default_rng(DATA_SEED)
    n1 = 1 << ctx.param(FFT_1D_LOG2)
    side = ctx.param(FFT_2D_SIDE)
    reps, runs = ctx.param(FFT_REPS), ctx.param(FFT_RUNS)
    signal = rng.standard_normal(n1) + 1j * rng.standard_normal(n1)
    image = rng.standard_normal((side, side)) + 1j * rng.standard_normal((side, side))
    t1 = ctx.repeat(lambda: _time_per_transform(np.fft.fft, signal, reps), runs)
    t2 = ctx.repeat(lambda: _time_per_transform(np.fft.fft2, image, reps), runs)
    convention = T("data.fft.note.flop_convention")
    metrics = [
        Metric.of(
            "fft1d_gflops",
            T("data.fft.metric.fft1d_gflops", log2=n1.bit_length() - 1, points=n1),
            "GFLOPS",
            Better.HIGHER,
            [fft_gflops(n1, t) for t in t1],
            note=convention,
        ),
        Metric.of(
            "fft1d_time",
            T("data.fft.metric.fft1d_time"),
            "ms",
            Better.LOWER,
            [t * MS_PER_S for t in t1],
        ),
        Metric.of(
            "fft2d_gflops",
            T("data.fft.metric.fft2d_gflops", side=side),
            "GFLOPS",
            Better.HIGHER,
            [fft_gflops(side * side, t) for t in t2],
            note=convention,
        ),
        Metric.of(
            "fft2d_time",
            T("data.fft.metric.fft2d_time"),
            "ms",
            Better.LOWER,
            [t * MS_PER_S for t in t2],
        ),
    ]
    info = {
        "workload": {"points_1d": n1, "side_2d": side, "dtype": "complex128"},
        "transforms_per_sample": reps,
        "numpy_version": np.__version__,
        "backend": T("data.fft.info.backend"),
    }
    return Outcome(metrics=metrics, info=info)
