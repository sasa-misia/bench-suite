"""memory.bandwidth: STREAM copy/scale/add/triad in GB/s with numpy, one thread and one thread
per core, arrays far larger than the last-level cache (portable)."""

from __future__ import annotations

import shutil
import sys
from functools import partial
from pathlib import Path

import psutil

from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import BenchSkipped, Better, Metric, Outcome
from benchsuite.domains.memory.stream import ARRAY_COUNT, ITEM_BYTES, KERNELS, Arrays, Team
from benchsuite.parameters.memory import (
    STREAM_ARRAY_MB,
    STREAM_ARRAYS_TOUCHED,
    STREAM_RUNS,
    STREAM_SCALAR,
    STREAM_TIMEOUT_S,
    STREAM_TRIAD_BLOCK,
)

MB = 1_000_000
GB = 1e9

TITLES = {
    "copy": T("memory.bandwidth.kernel.copy"),
    "scale": T("memory.bandwidth.kernel.scale"),
    "add": T("memory.bandwidth.kernel.add"),
    "triad": T("memory.bandwidth.kernel.triad"),
}
MODE_SINGLE = T("memory.bandwidth.mode.single")
MODE_MULTI = T("memory.bandwidth.mode.multi")


def stream_bytes(kernel: str, elements: int) -> int:
    """Bytes counted by the STREAM rules for one pass of `kernel`."""
    return STREAM_ARRAYS_TOUCHED[kernel] * ITEM_BYTES * elements


def _gbs(team: Team, kernel: str, moved: int) -> float:
    return moved / team.time(kernel) / GB


def _measure(ctx: Context, arrays: Arrays, threads: int, suffix: str, mode: Text) -> list[Metric]:
    runs = ctx.param(STREAM_RUNS)
    arrays.reset()
    team = Team(arrays, threads, STREAM_TIMEOUT_S)
    metrics: list[Metric] = []
    try:
        for kernel in KERNELS:
            ctx.progress(T("memory.bandwidth.progress.kernel", kernel=kernel, mode=mode))
            moved = stream_bytes(kernel, arrays.elements)
            samples = ctx.repeat(partial(_gbs, team, kernel, moved), runs=runs)
            metrics.append(
                Metric.of(
                    f"{kernel}_{suffix}",
                    T("memory.bandwidth.metric.kernel", kernel=TITLES[kernel], mode=mode),
                    "GB/s",
                    Better.HIGHER,
                    samples,
                    note=T("memory.bandwidth.note.processes", count=threads)
                    if threads > 1
                    else T("memory.bandwidth.note.one_process"),
                )
            )
    finally:
        team.close()
    arrays.check()
    return metrics


SHM_DIR = Path("/dev/shm")


def shared_memory_free() -> int | None:
    """Free bytes of the tmpfs behind POSIX shared memory (Linux); None where it does not apply."""
    if not sys.platform.startswith("linux") or not SHM_DIR.is_dir():
        return None
    return shutil.disk_usage(SHM_DIR).free


def run(ctx: Context) -> Outcome:
    array_mb = ctx.param(STREAM_ARRAY_MB)
    need = ARRAY_COUNT * array_mb * MB
    available = psutil.virtual_memory().available
    if available < need:
        raise BenchSkipped(
            T("memory.bandwidth.skip.low_ram", need_gb=need / GB, available_gb=available / GB)
        )
    shm_free = shared_memory_free()
    if shm_free is not None and shm_free < need:
        # Linux backs shared memory with /dev/shm (tmpfs): containers default to 64 MB, and
        # touching pages beyond it kills the process with SIGBUS instead of raising.
        raise BenchSkipped(
            T(
                "memory.bandwidth.skip.low_shm",
                path=str(SHM_DIR),
                free_mb=shm_free / MB,
                need_mb=need / MB,
            )
        )
    elements = array_mb * MB // ITEM_BYTES
    threads = ctx.platform.worker_count
    arrays = Arrays(elements, STREAM_SCALAR, STREAM_TRIAD_BLOCK)
    try:
        metrics = _measure(ctx, arrays, 1, "1t", MODE_SINGLE)
        metrics += _measure(ctx, arrays, threads, "nt", MODE_MULTI)
    finally:
        arrays.close()
    return Outcome(
        metrics=metrics,
        info={
            "workload": {
                "array_mb": array_mb,
                "arrays": ARRAY_COUNT,
                "scalar": STREAM_SCALAR,
                "triad_block": STREAM_TRIAD_BLOCK,
            },
            "total_mb": ARRAY_COUNT * array_mb,
            "processes_nt": threads,
            "byte_counting": T("memory.bandwidth.info.byte_counting"),
            "implementation": T("memory.bandwidth.info.implementation"),
        },
    )
