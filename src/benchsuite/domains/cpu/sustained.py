"""cpu.sustained: all-core FP64 load for a fixed time, throughput sampled every second, to see
how much of the boost performance the machine keeps when it heats up (throttling)."""

from __future__ import annotations

import csv
import multiprocessing
import statistics
import time
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any

import psutil

from benchsuite.core import conditions, scheduling
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.domains.cpu import sustained_analysis, sustained_work
from benchsuite.domains.cpu.blas import GIGA, matmul_flops
from benchsuite.parameters.cpu import (
    SUSTAINED_COOLDOWN_S,
    SUSTAINED_DROP_WARN_PCT,
    SUSTAINED_DURATION_S,
    SUSTAINED_INITIAL_WINDOW_S,
    SUSTAINED_MATRIX_N,
    SUSTAINED_OSCILLATION_WARN_CV_PCT,
    SUSTAINED_POLL_S,
    SUSTAINED_PROGRESS_EVERY,
    SUSTAINED_SAMPLE_S,
    SUSTAINED_SEED,
    SUSTAINED_SETTLE_S,
    SUSTAINED_STARTUP_TIMEOUT_S,
)

UNIT = "GFLOPS"


def _freq_mhz() -> float | None:
    try:
        freq = psutil.cpu_freq()
    except (OSError, NotImplementedError, RuntimeError):
        return None
    return float(freq.current) if freq is not None and freq.current else None


def _wait_started(counters: Any, procs: list[BaseProcess]) -> None:
    deadline = time.perf_counter() + SUSTAINED_STARTUP_TIMEOUT_S
    while not all(counters[i] > 0 for i in range(len(procs))):
        dead = [p for p in procs if not p.is_alive()]
        if dead:
            raise RuntimeError(f"load process exited (exit code {dead[0].exitcode})")
        if time.perf_counter() > deadline:
            raise RuntimeError(
                f"load processes did not start within {SUSTAINED_STARTUP_TIMEOUT_S} s"
            )
        time.sleep(SUSTAINED_POLL_S)


def _sample(
    ctx: Context, counters: Any, workers: int, duration: float
) -> list[tuple[float, float, float | None]]:
    """(elapsed s, GFLOPS in the last interval, CPU MHz) once per sample interval."""
    flops = matmul_flops(SUSTAINED_MATRIX_N)
    rows: list[tuple[float, float, float | None]] = []
    start = prev_t = time.perf_counter()
    prev_count = sum(counters[i] for i in range(workers))
    tick = 1
    while prev_t - start < duration:
        time.sleep(max(0.0, start + tick * SUSTAINED_SAMPLE_S - time.perf_counter()))
        now = time.perf_counter()
        count = sum(counters[i] for i in range(workers))
        rows.append(
            (now - start, (count - prev_count) * flops / (now - prev_t) / GIGA, _freq_mhz())
        )
        prev_t, prev_count, tick = now, count, tick + 1
        if tick % SUSTAINED_PROGRESS_EVERY == 0:
            ctx.progress(
                T(
                    "cpu.sustained.progress.sample",
                    elapsed=now - start,
                    duration=duration,
                    gflops=rows[-1][1],
                )
            )
    return rows


def _load(ctx: Context, workers: int, duration: float) -> list[tuple[float, float, float | None]]:
    spawn = multiprocessing.get_context("spawn")
    counters = spawn.RawArray("q", workers)
    stop = spawn.RawValue("b", 0)
    procs: list[BaseProcess] = [
        spawn.Process(
            target=sustained_work.worker,
            args=(i, SUSTAINED_MATRIX_N, SUSTAINED_SEED, counters, stop),
            daemon=True,
        )
        for i in range(workers)
    ]
    for p in procs:
        p.start()
    scheduling.adopt_workers("python")
    try:
        _wait_started(counters, procs)
        return _sample(ctx, counters, workers, duration)
    finally:
        stop.value = 1
        for p in procs:
            p.join(SUSTAINED_STARTUP_TIMEOUT_S)
            if p.is_alive():
                p.terminate()


def _save_curve(path: Path, rows: list[tuple[float, float, float | None]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["elapsed_s", "gflops", "cpu_freq_mhz"])
        for t, g, f in rows:
            writer.writerow([f"{t:.3f}", f"{g:.2f}", "" if f is None else f"{f:.0f}"])


def run(ctx: Context) -> Outcome:
    duration = ctx.param(SUSTAINED_DURATION_S)
    workers = ctx.platform.logical_cpus
    on_battery = conditions.on_battery()
    ctx.progress(T("cpu.sustained.progress.cooldown", seconds=SUSTAINED_COOLDOWN_S))
    time.sleep(SUSTAINED_COOLDOWN_S)
    ctx.progress(T("cpu.sustained.progress.start", processes=workers, duration=duration))
    rows = _load(ctx, workers, duration)
    _save_curve(ctx.raw_dir / "sustained_curve.csv", rows)
    curve = [g for _, g, _ in rows]
    analysis = sustained_analysis.analyze(
        curve, SUSTAINED_SAMPLE_S, SUSTAINED_SETTLE_S, SUSTAINED_INITIAL_WINDOW_S
    )
    metrics = sustained_analysis.metrics_for(analysis, UNIT)
    freqs = [f for _, _, f in rows if f is not None]
    info: dict[str, Any] = {
        "workload": {
            "duration_s": duration,
            "matrix_n": SUSTAINED_MATRIX_N,
            "sample_s": SUSTAINED_SAMPLE_S,
            "settle_s": SUSTAINED_SETTLE_S,
            "initial_window_s": SUSTAINED_INITIAL_WINDOW_S,
            "cooldown_s": SUSTAINED_COOLDOWN_S,
        },
        "processes": workers,
        "kernel": T("cpu.sustained.info.kernel", n=SUSTAINED_MATRIX_N),
        "on_battery": on_battery,
        "curve_csv": "sustained_curve.csv",
    }
    if freqs:
        metrics.append(
            Metric.of(
                "cpu_freq",
                T("cpu.sustained.metric.cpu_freq"),
                "MHz",
                Better.INFO,
                freqs,
                note=T("cpu.sustained.note.cpu_freq"),
                series=True,  # one reading per second of the same load
            )
        )
        info["cpu_freq_mhz_median"] = statistics.median(freqs)
    return Outcome(
        metrics=metrics,
        info=info,
        findings=sustained_analysis.findings_for(
            analysis, SUSTAINED_DROP_WARN_PCT, SUSTAINED_OSCILLATION_WARN_CV_PCT, on_battery
        ),
    )
