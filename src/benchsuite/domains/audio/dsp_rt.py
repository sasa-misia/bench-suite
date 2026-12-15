"""audio.dsp_rt: a DAW-like real-time engine on Windows (native AudioRtProbe).

The probe is built as an exe with `core.native.build`. When the exe cannot be started (an
antivirus such as Bitdefender may block or quarantine a freshly compiled unsigned exe), the
same source runs in-process in the signed powershell.exe through `audio_rt_probe.ps1`
(Add-Type). Which path ran is recorded in `info["probe_host"]`.
"""

from __future__ import annotations

import json
import math
from typing import Any

from benchsuite.core import native, proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Outcome
from benchsuite.core.paths import repo_root
from benchsuite.domains.audio import rt_report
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
    DSP_RUNS,
    DSP_SEARCH_RESOLUTION_PCT,
    DSP_TRACK_STAGES,
    SAMPLE_RATE,
)

PROBE = "AudioRtProbe"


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


def _run_probe(ctx: Context, args: list[str]) -> tuple[dict[str, Any], str]:
    log = ctx.raw_dir / "audio_rt_probe.log"
    exe = native.build(PROBE, ctx.paths, unsafe=False)
    timeout_s = probe_timeout_s(ctx)
    try:
        data = native.run_json(exe, args, timeout_s=timeout_s, log_to=log)
        return data, "exe"
    except proc.ProcessError as exc:
        if "cannot start" not in str(exc):
            raise
        ctx.log.warning("probe exe blocked (%s): falling back to Add-Type", exc)
    script = repo_root() / "native" / "windows" / "audio_rt_probe.ps1"
    data = proc.powershell_json(script, args, timeout_s=timeout_s, log_to=log)
    return data, "powershell-add-type"


def workload(ctx: Context) -> dict[str, Any]:
    """Every parameter that defines what the metrics measure (same keys = same workload)."""
    return {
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


def run(ctx: Context) -> Outcome:
    ctx.progress(T("audio.dsp_rt.progress.run"))
    data, host = _run_probe(ctx, probe_args(ctx))
    (ctx.raw_dir / "audio_rt_probe.json").write_text(json.dumps(data, indent=1), "utf-8")
    info: dict[str, Any] = {
        "probe_host": host,
        "mmcss": data.get("mmcss"),
        "high_res_timer": data.get("high_res_timer"),
        "calibration": data.get("calibration"),
        "logical_cpus": data.get("logical_cpus"),
        "ladder_cpu": data.get("ladder_cpu"),
        "ladder_pinned": data.get("ladder_pinned"),
        "dpc": data.get("dpc"),
        "ladder": rt_report.ladder_table(data),
        "workload": workload(ctx),
    }
    if "dpc_error" in data:
        info["dpc_error"] = data["dpc_error"]
    return Outcome(metrics=rt_report.metrics(data), info=info, findings=rt_report.findings(data))
