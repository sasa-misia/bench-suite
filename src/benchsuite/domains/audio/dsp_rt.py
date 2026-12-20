"""audio.dsp_rt: a DAW-like real-time engine, the same C code on Windows, Linux and macOS.

The probe `native/portable/audiort.c` is built with `zig cc` (`core.native.build_c`), so the
DSP kernel, the pacing and the statistics are the same everywhere; only the real-time
scheduling the system grants differs, and the result says which one and whether it was granted.
An antivirus may block a freshly compiled unsigned exe (known issue `av-blocks-probes`): the
benchmark then fails with that reason.
"""

from __future__ import annotations

import json
import math
from typing import Any

from benchsuite.core import native
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Outcome
from benchsuite.domains.audio import rt_report
from benchsuite.domains.dev.tools import ZIG_ID
from benchsuite.parameters.audio import (
    DSP_BUDGET_PCT,
    DSP_BUFFERS,
    DSP_CALIBRATION_REPS,
    DSP_CHAIN_BUFFERS,
    DSP_CHAIN_MIN_CALLBACKS,
    DSP_CHAIN_SECONDS,
    DSP_DPC_BASELINE_S,
    DSP_DPC_INTERVAL_MS,
    DSP_JITTER_COUNT,
    DSP_JITTER_PERIOD_US,
    DSP_LADDER_CALIB_MIN_CALLBACKS,
    DSP_LADDER_CALIB_ROUNDS,
    DSP_LADDER_CALIB_SECONDS,
    DSP_LADDER_MIN_CALLBACKS,
    DSP_LADDER_SECONDS,
    DSP_LADDER_TRACK_MAX_STEP,
    DSP_LADDER_TRACK_WINDOW,
    DSP_LOAD_PCT,
    DSP_MAX_TRACKS,
    DSP_PROBE_TIMEOUT_MARGIN,
    DSP_PROBE_TIMEOUT_S,
    DSP_RT_PRIORITY,
    DSP_RUNS,
    DSP_SEARCH_RESOLUTION_PCT,
    DSP_TRACK_STAGES,
    SAMPLE_RATE,
)

PROBE = "audiort"


def _csv(values: tuple[int, ...]) -> str:
    return ",".join(str(v) for v in values)


def probe_args(ctx: Context) -> list[str]:
    options: dict[str, object] = {
        "rate": SAMPLE_RATE,
        "buffers": _csv(DSP_BUFFERS),
        "ladder-seconds": ctx.param(DSP_LADDER_SECONDS),
        "ladder-min-callbacks": ctx.param(DSP_LADDER_MIN_CALLBACKS),
        "load-pct": DSP_LOAD_PCT,
        "chain-buffers": _csv(DSP_CHAIN_BUFFERS),
        "chain-seconds": ctx.param(DSP_CHAIN_SECONDS),
        "chain-min-callbacks": ctx.param(DSP_CHAIN_MIN_CALLBACKS),
        "budget-pct": DSP_BUDGET_PCT,
        "track-iters": DSP_TRACK_STAGES,
        "max-tracks": DSP_MAX_TRACKS,
        "search-resolution-pct": DSP_SEARCH_RESOLUTION_PCT,
        "jitter-period-us": DSP_JITTER_PERIOD_US,
        "jitter-count": ctx.param(DSP_JITTER_COUNT),
        "dpc-baseline-seconds": ctx.param(DSP_DPC_BASELINE_S),
        "dpc-interval-ms": DSP_DPC_INTERVAL_MS,
        "runs": ctx.param(DSP_RUNS),
        "calib-reps": DSP_CALIBRATION_REPS,
        "ladder-calib-seconds": DSP_LADDER_CALIB_SECONDS,
        "ladder-calib-min-callbacks": DSP_LADDER_CALIB_MIN_CALLBACKS,
        "ladder-calib-rounds": DSP_LADDER_CALIB_ROUNDS,
        "ladder-track-window": DSP_LADDER_TRACK_WINDOW,
        "ladder-track-max-step": DSP_LADDER_TRACK_MAX_STEP,
        "rt-priority": DSP_RT_PRIORITY,
    }
    args: list[str] = []
    for key, value in options.items():
        args += [f"--{key}", str(value)]
    return args


def _callback_seconds(buffer: int, seconds: float, min_callbacks: int) -> float:
    """How long the probe streams one buffer size: the seconds asked, or the minimum count of
    callbacks when that takes longer (large buffers)."""
    return max(seconds, min_callbacks * buffer / SAMPLE_RATE)


def expected_seconds(ctx: Context) -> float:
    """Estimate of the probe's measuring time, from the same parameters it receives. The track
    search is a doubling then a bisection: at most twice log2(max tracks) trials. Not a strict
    upper bound: trials over capacity run longer than their paced time, and calibration and
    start-up are left out; DSP_PROBE_TIMEOUT_MARGIN covers them."""
    trials = 2 * math.ceil(math.log2(DSP_MAX_TRACKS))
    ladder = sum(
        _callback_seconds(b, ctx.param(DSP_LADDER_SECONDS), ctx.param(DSP_LADDER_MIN_CALLBACKS))
        + DSP_LADDER_CALIB_ROUNDS
        * _callback_seconds(b, DSP_LADDER_CALIB_SECONDS, DSP_LADDER_CALIB_MIN_CALLBACKS)
        for b in DSP_BUFFERS
    )
    chains = trials * sum(
        _callback_seconds(b, ctx.param(DSP_CHAIN_SECONDS), ctx.param(DSP_CHAIN_MIN_CALLBACKS))
        for b in DSP_CHAIN_BUFFERS
    )
    once = ctx.param(DSP_DPC_BASELINE_S) + ctx.param(DSP_JITTER_COUNT) * DSP_JITTER_PERIOD_US / 1e6
    return once + ctx.param(DSP_RUNS) * (ladder + chains)


def probe_timeout_s(ctx: Context) -> float:
    return max(DSP_PROBE_TIMEOUT_S, expected_seconds(ctx) * DSP_PROBE_TIMEOUT_MARGIN)


def _run_probe(ctx: Context, args: list[str]) -> dict[str, Any]:
    exe = native.build_c(PROBE, ctx.paths, ctx.tools.path(ZIG_ID), log_dir=ctx.raw_dir)
    data: dict[str, Any] = native.run_json(
        exe, args, timeout_s=probe_timeout_s(ctx), log_to=ctx.raw_dir / "audio_rt_probe.log"
    )
    return data


def workload(ctx: Context, probe_version: int, rt_granted: bool) -> dict[str, Any]:
    """Every parameter that defines what the metrics measure (same keys = same workload). The
    system is not one of them: the engine is the same everywhere, which is what lets PCs with
    different systems be compared. Real-time scheduling is: threads at normal priority are
    another workload, not a slower PC."""
    return {
        # The probe's PROBE_VERSION changes when what it measures changes; version 5 is the C
        # engine of 0.2.5 (before: AudioRtProbe in C#, Windows only, no "engine" key).
        "engine": f"audiort-c-{probe_version}",
        "rt_priority": rt_granted,
        "sample_rate": SAMPLE_RATE,
        "buffers": _csv(DSP_BUFFERS),
        "ladder_s": ctx.param(DSP_LADDER_SECONDS),
        "ladder_min_callbacks": ctx.param(DSP_LADDER_MIN_CALLBACKS),
        "load_target_pct": DSP_LOAD_PCT,
        "chain_buffers": _csv(DSP_CHAIN_BUFFERS),
        "chain_s": ctx.param(DSP_CHAIN_SECONDS),
        "budget_pct": DSP_BUDGET_PCT,
        "track_stages": DSP_TRACK_STAGES,
        "jitter_period_us": DSP_JITTER_PERIOD_US,
        "jitter_count": ctx.param(DSP_JITTER_COUNT),
        "runs": ctx.param(DSP_RUNS),
    }


INFO_KEYS = (
    "os",
    "rt_priority",
    "rt_priority_every_thread",
    "high_res_timer",
    "calibration",
    "logical_cpus",
    "ladder_cpu",
    "ladder_cpu_rank_source",
    "ladder_pinned",
    "dpc_source",
    "dpc",
    "dpc_error",
)


def run(ctx: Context) -> Outcome:
    ctx.progress(T("audio.dsp_rt.progress.run"))
    data = _run_probe(ctx, probe_args(ctx))
    (ctx.raw_dir / "audio_rt_probe.json").write_text(json.dumps(data, indent=1), "utf-8")
    info: dict[str, Any] = {k: data[k] for k in INFO_KEYS if k in data}
    info["ladder"] = rt_report.ladder_table(data)
    info["build"] = " ".join(native.c_flags())
    rt_granted = bool(data["rt_priority"]["granted"]) and bool(data["rt_priority_every_thread"])
    info["workload"] = workload(ctx, int(data["probe_version"]), rt_granted)
    return Outcome(metrics=rt_report.metrics(data), info=info, findings=rt_report.findings(data))
