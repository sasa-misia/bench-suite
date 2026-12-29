"""memory.latency: load-to-use latency of each cache level and of DRAM (pointer chase over a
random single-cycle chain, native probe), plus read bandwidth from the same probe: C# on
Windows, the same algorithm in C elsewhere (native/windows/MemProbe.cs, native/portable/)."""

from __future__ import annotations

import csv
import statistics
from pathlib import Path

from benchsuite.core import native, scheduling
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.domains.dev.tools import ZIG_ID
from benchsuite.domains.memory.latency_analysis import KB, ProbeResult, parse, pick_levels
from benchsuite.parameters.memory import (
    LATENCY_CACHE_FIT_PCT,
    LATENCY_DRAM_MIN_LLC_MULTIPLE,
    LATENCY_MAX_KB,
    LATENCY_MIDPOINT_FROM_LEVEL,
    LATENCY_MIN_KB,
    LATENCY_MIN_TIME_MS,
    LATENCY_NICE,
    LATENCY_RUNS,
    LATENCY_STEPS_PER_OCTAVE,
    PROBE_READ_BUFFER_MB,
    PROBE_READ_RUNS,
    PROBE_TIMEOUT_S,
)

BENCH_ID = "memory.latency"
PROBE = "MemProbe"
TITLES = {
    "l1": T("memory.latency.metric.l1"),
    "l2": T("memory.latency.metric.l2"),
    "l3": T("memory.latency.metric.l3"),
    "dram": T("memory.latency.metric.dram"),
}
# How each probe reads the bandwidth buffer: both are scalar 64-bit loads with 8 independent
# accumulators, so read_1t/read_nt are the same workload on every OS.
READ_METHOD = {
    "windows": T("memory.latency.info.read_method_csharp"),
    "portable": T("memory.latency.info.read_method_c"),
}


def probe_args(ctx: Context) -> list[str]:
    return [
        "--min-kb",
        str(LATENCY_MIN_KB),
        "--max-kb",
        str(ctx.param(LATENCY_MAX_KB)),
        "--steps",
        str(ctx.param(LATENCY_STEPS_PER_OCTAVE)),
        "--min-ms",
        str(ctx.param(LATENCY_MIN_TIME_MS)),
        "--runs",
        str(ctx.param(LATENCY_RUNS)),
        "--bw-mb",
        str(ctx.param(PROBE_READ_BUFFER_MB)),
        "--bw-runs",
        str(ctx.param(PROBE_READ_RUNS)),
    ]


def metrics_for(result: ProbeResult) -> list[Metric]:
    levels = pick_levels(
        result.ladder,
        result.cache_bytes,
        LATENCY_CACHE_FIT_PCT,
        LATENCY_DRAM_MIN_LLC_MULTIPLE,
        LATENCY_MIDPOINT_FROM_LEVEL,
    )
    metrics = [
        Metric.of(
            f"{key}_ns",
            TITLES[key],
            "ns",
            Better.LOWER,
            point.ns,
            note=T("memory.latency.note.working_set", kb=point.bytes // KB),
        )
        for key, point in levels.items()
    ]
    metrics += [
        Metric.of(
            "read_1t", T("memory.latency.metric.read_1t"), "GB/s", Better.HIGHER, result.read_1t
        ),
        Metric.of(
            "read_nt",
            T("memory.latency.metric.read_nt"),
            "GB/s",
            Better.HIGHER,
            result.read_nt,
            note=T("memory.latency.note.threads", count=result.threads_nt),
        ),
    ]
    return metrics


def _save_ladder(path: Path, result: ProbeResult) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["bytes", "kb", "median_ns", "samples_ns"])
        for p in result.ladder:
            samples = " ".join(f"{v:.3f}" for v in p.ns)
            writer.writerow([p.bytes, p.bytes // KB, f"{statistics.median(p.ns):.3f}", samples])


def _probe(ctx: Context) -> Path:
    """Windows: the C# probe (csc ships with Windows). Elsewhere: the same probe in C, built with
    zig cc (a declared tool of this benchmark on Linux/macOS)."""
    if ctx.platform.os == "windows":
        return native.build(PROBE, ctx.paths)
    return native.build_c("memprobe", ctx.paths, ctx.tools.path(ZIG_ID), log_dir=ctx.raw_dir)


def run(ctx: Context) -> Outcome:
    exe = _probe(ctx)
    ctx.progress(T("memory.latency.progress.ladder", min_kb=LATENCY_MIN_KB))
    priority = scheduling.needed(BENCH_ID)
    raises_itself = ctx.platform.os != "windows"  # there a program is given it when it starts
    doc = native.run_json(
        exe,
        [
            *probe_args(ctx),
            *(
                ["--nice", str(LATENCY_NICE)]
                if raises_itself and priority is scheduling.Priority.HIGH
                else []
            ),
        ],
        timeout_s=PROBE_TIMEOUT_S,
        log_to=ctx.raw_dir / "memprobe.txt",
        priority=scheduling.Priority.NORMAL if raises_itself else priority,
    )
    result = parse(doc)
    raised = result.priority
    if raised is not None:
        given = str(raised.get("given"))
        # Its word on the latency; for the bandwidth it goes back to what it started with.
        scheduling.correct(scheduling.Given(exe.name, priority.value, given, None))
        if given != priority:
            ctx.progress(
                T(
                    "memory.latency.progress.priority_refused",
                    given=given,
                    error=str(raised.get("error")),
                )
            )
    metrics = metrics_for(result)
    # C# with a pinned thread on Windows, C without pinning elsewhere: a thread that moves between
    # cores changes the latency, not the memory. The read bandwidth is the same on every system.
    probe = {
        "probe": "csharp" if ctx.platform.os == "windows" else "c",
        "pinned": result.cpu.get("pinned"),
    }
    if raised is not None and raised.get("given") == priority:
        # Runs older than this ran at normal priority: not the same measure.
        probe["priority"] = priority.value
    _save_ladder(ctx.raw_dir / "latency_ladder.csv", result)
    return Outcome(
        metrics=metrics,
        info={
            "metric_workload": {m.key: probe for m in metrics if m.key.endswith("_ns")},
            "workload": {
                "probe_version": result.version,
                "node_bytes": result.node_bytes,
                "min_kb": LATENCY_MIN_KB,
                "max_kb": ctx.param(LATENCY_MAX_KB),
                "steps_per_octave": ctx.param(LATENCY_STEPS_PER_OCTAVE),
                "read_buffer_mb": result.read_buffer_mb,
            },
            "ladder_ns": {
                f"{p.bytes // KB} KB": round(statistics.median(p.ns), 2) for p in result.ladder
            },
            "caches": [dict(c) for c in result.caches],
            "cpu": dict(result.cpu),
            "method": T("memory.latency.info.method", node_bytes=result.node_bytes),
            "read_method": READ_METHOD["windows" if ctx.platform.os == "windows" else "portable"],
            "ladder_csv": "latency_ladder.csv",
        },
    )
