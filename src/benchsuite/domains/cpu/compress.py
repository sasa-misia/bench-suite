"""cpu.compress: zlib and lzma (xz) compression/decompression of a mixed corpus, on one core
and on all cores (one process per logical CPU), with the multi-core scaling."""

from __future__ import annotations

import multiprocessing
import time
from functools import partial
from multiprocessing.pool import Pool

from benchsuite.core import scheduling
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.core.stats import geomean
from benchsuite.domains.cpu import compress_work, corpus
from benchsuite.domains.cpu.compress_work import OPS, Settings
from benchsuite.parameters.core import INTERRUPT_POLL_S
from benchsuite.parameters.cpu import (
    COMPRESS_RUNS,
    COMPRESS_TASKS_PER_PROCESS,
    CORPUS_SEED,
    DECOMPRESS_REPEATS,
    LZMA_CORPUS_MB,
    LZMA_PRESET,
    ZLIB_CORPUS_MB,
    ZLIB_LEVEL,
)

TITLES = {
    "zlib_compress": T("cpu.compress.op.zlib_compress", level=ZLIB_LEVEL),
    "zlib_decompress": T("cpu.compress.op.zlib_decompress"),
    "lzma_compress": T("cpu.compress.op.lzma_compress", preset=LZMA_PRESET),
    "lzma_decompress": T("cpu.compress.op.lzma_decompress"),
}


def _settings(ctx: Context) -> Settings:
    return Settings(
        zlib_bytes=ctx.param(ZLIB_CORPUS_MB) * corpus.MB,
        lzma_bytes=ctx.param(LZMA_CORPUS_MB) * corpus.MB,
        zlib_level=ZLIB_LEVEL,
        lzma_preset=LZMA_PRESET,
        decompress_repeats=ctx.param(DECOMPRESS_REPEATS),
        seed=CORPUS_SEED,
    )


def _one_thread(op: str) -> float:
    start = time.perf_counter()
    done = compress_work.work(op)
    return done / (time.perf_counter() - start) / corpus.MB


def _all_cores(pool: Pool, processes: int, op: str) -> float:
    start = time.perf_counter()
    # Several tasks per process, taken one at a time: with one each, on CPUs with fast and slow
    # cores the fast ones would sit idle waiting for the slowest.
    tasks = [op] * (processes * COMPRESS_TASKS_PER_PROCESS)
    result = pool.map_async(compress_work.work, tasks, chunksize=1)
    # On Windows Python does not see a Ctrl+C while it waits without a limit: wait in steps. The
    # result still arrives the moment it is ready, so the time measured does not change.
    while not result.ready():
        result.wait(INTERRUPT_POLL_S)
    done = sum(result.get())
    return done / (time.perf_counter() - start) / corpus.MB


def scaling_metrics(
    single: dict[str, float], multi: dict[str, float], logical: int, physical: int | None
) -> list[Metric]:
    """Speed-up nT/1T (geometric mean over the operations) and its efficiency per core."""
    speedup = geomean([multi[op] / single[op] for op in OPS])
    return [
        Metric.of(
            "speedup_nt",
            T("cpu.compress.metric.speedup_nt"),
            "x",
            Better.INFO,  # derived from the speeds above, which are scored themselves
            speedup,
            note=T("cpu.compress.note.speedup_geomean", ops=len(OPS)),
        ),
        Metric.of(
            "efficiency_logical",
            T("cpu.compress.metric.efficiency_logical"),
            "%",
            Better.INFO,
            speedup / logical * 100,
            note=T("cpu.compress.note.logical_cpus", count=logical),
        ),
    ] + (
        []
        if physical is None  # cores not reported by the OS: no per-core figure, not a guess
        else [
            Metric.of(
                "efficiency_physical",
                T("cpu.compress.metric.efficiency_physical"),
                "%",
                Better.INFO,
                speedup / physical * 100,
                note=T("cpu.compress.note.physical_cores", count=physical),
            )
        ]
    )


def run(ctx: Context) -> Outcome:
    settings = _settings(ctx)
    runs = ctx.param(COMPRESS_RUNS)
    logical = ctx.platform.logical_cpus
    data = compress_work.prepare(settings)
    metrics: list[Metric] = []
    single: dict[str, float] = {}
    multi: dict[str, float] = {}
    for op in OPS:
        ctx.progress(T("cpu.compress.progress.single", op=TITLES[op]))
        samples = ctx.repeat(partial(_one_thread, op), runs=runs)
        metrics.append(
            Metric.of(
                f"{op}_1t",
                T("cpu.compress.metric.single", op=TITLES[op]),
                "MB/s",
                Better.HIGHER,
                samples,
            )
        )
        single[op] = metrics[-1].value
    spawn = multiprocessing.get_context("spawn")
    with spawn.Pool(logical, compress_work.init_worker, (settings,)) as pool:
        scheduling.adopt_workers("python")
        for op in OPS:
            ctx.progress(T("cpu.compress.progress.multi", op=TITLES[op], processes=logical))
            samples = ctx.repeat(partial(_all_cores, pool, logical, op), runs=runs)
            metrics.append(
                Metric.of(
                    f"{op}_nt",
                    T("cpu.compress.metric.multi", op=TITLES[op]),
                    "MB/s",
                    Better.HIGHER,
                    samples,
                    note=T("cpu.compress.note.processes", count=logical),
                )
            )
            multi[op] = metrics[-1].value
    metrics += scaling_metrics(single, multi, logical, ctx.platform.physical_cpus)
    return Outcome(
        metrics=metrics,
        info={
            "workload": {
                "zlib_corpus_mb": settings.zlib_bytes / corpus.MB,
                "lzma_corpus_mb": settings.lzma_bytes / corpus.MB,
                "zlib_level": settings.zlib_level,
                "lzma_preset": settings.lzma_preset,
                "decompress_repeats": settings.decompress_repeats,
                "corpus_seed": settings.seed,
                "tasks_per_process": COMPRESS_TASKS_PER_PROCESS,
            },
            "corpus_sha256_16": corpus.digest(data.zlib_plain),
            "zlib_ratio": round(len(data.zlib_plain) / len(data.zlib_packed), 2),
            "lzma_ratio": round(len(data.lzma_plain) / len(data.lzma_packed), 2),
            "processes": logical,
            "speedup_by_op": {op: round(multi[op] / single[op], 2) for op in OPS},
            "throughput_counts": T("cpu.compress.info.throughput_counts"),
        },
    )
