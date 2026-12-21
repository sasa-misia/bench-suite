"""audio.driver_latency: which driver delays audio, from the Windows kernel trace (ETW).

The probe `native/windows/etwdpc.c` (built with zig) traces DPCs and interrupt handlers for a
few seconds on an idle PC and attributes each one to the driver it ran in: what LatencyMon
shows, with nothing installed. A kernel trace session needs an administrator: without one the
probe alone is started with the Windows prompt (`core.elevate`). The session has our own name
and is always stopped: by the probe after its fixed duration, on Ctrl+C, at the start of the next
trace, and (when we already are administrator) by `--stop` after a failed probe.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from benchsuite.core import elevate, native, proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.dev.tools import ZIG_ID
from benchsuite.parameters.audio import (
    DRIVER_EXEC_WARN_US,
    DRIVER_HOST_MODULES,
    DRIVER_OVER_US,
    DRIVER_SETTLE_S,
    DRIVER_TABLE_ROWS,
    DRIVER_TRACE_SECONDS,
    DRIVER_TRACE_SESSION,
    DRIVER_TRACE_STOP_TIMEOUT_S,
    DRIVER_TRACE_TIMEOUT_MARGIN_S,
    DRIVER_WINDOW_S,
    SECONDS_PER_MIN,
)

PROBE = "etwdpc"
# The name the Windows administrator prompt shows (the probe is not signed).
EXE_NAME = "bench-suite-driver-latency"
AREA = "audio"
KINDS = ("dpc", "isr")


def probe_args(ctx: Context) -> list[str]:
    return [
        "--session", DRIVER_TRACE_SESSION,
        "--seconds", str(ctx.param(DRIVER_TRACE_SECONDS)),
        "--settle", str(DRIVER_SETTLE_S),
        "--windows", str(round(ctx.param(DRIVER_TRACE_SECONDS) / DRIVER_WINDOW_S)),
        "--over-us", ",".join(str(v) for v in DRIVER_OVER_US),
    ]  # fmt: skip


def _probe(ctx: Context) -> Path:
    return native.build_c(
        PROBE,
        ctx.paths,
        ctx.tools.path(ZIG_ID),
        log_dir=ctx.raw_dir,
        libs=("advapi32",),
        exe_name=EXE_NAME,
    )


def _trace(ctx: Context) -> dict[str, Any]:
    exe = _probe(ctx)
    timeout = ctx.param(DRIVER_TRACE_SECONDS) + DRIVER_TRACE_TIMEOUT_MARGIN_S
    log = ctx.raw_dir / "driver_latency.log"
    try:
        data: dict[str, Any] = elevate.run_json_as_admin(
            exe,
            probe_args(ctx),
            out=ctx.raw_dir / "driver_latency.json",
            is_admin=ctx.platform.is_admin,
            purpose=T("audio.driver_latency.purpose", seconds=ctx.param(DRIVER_TRACE_SECONDS)),
            say=ctx.progress,
            timeout_s=timeout,
            log_to=log,
        )
    except proc.ProcessError as err:
        if ctx.platform.is_admin:
            # A killed probe cannot stop its kernel session: stop it by name, then report the
            # error. Without rights the probe stops it itself after its fixed duration.
            try:
                native.run_json(
                    exe,
                    ["--session", DRIVER_TRACE_SESSION, "--stop"],
                    timeout_s=DRIVER_TRACE_STOP_TIMEOUT_S,
                    log_to=log,
                )
            except proc.ProcessError as stop:
                # The trace's own error is the one to report; the failed stop goes with it.
                raise proc.ProcessError(f"{err}; stopping the session also failed: {stop}") from err
        raise
    return data


def workload(data: Mapping[str, Any]) -> dict[str, Any]:
    """What defines the numbers: same keys = same workload."""
    return {
        "engine": f"etwdpc-{data['probe_version']}",
        "seconds": data["seconds"],
        "windows": data["windows"],
        "settle_s": data["settle_s"],
        "over_us": ",".join(f"{v:g}" for v in data["over_us"]),
    }


def driver_name(row: Mapping[str, Any]) -> Any:
    return row["name"] or T("audio.driver_latency.unknown_module")


def slowest(data: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Drivers by their longest DPC or ISR, slowest first."""
    rows: list[Mapping[str, Any]] = list(data["drivers"])
    return sorted(rows, key=lambda r: -max(r["dpc_max_us"], r["isr_max_us"]))


def metrics(data: Mapping[str, Any]) -> list[Metric]:
    window_min = float(data["seconds"]) / int(data["windows"]) / SECONDS_PER_MIN
    out: list[Metric] = []
    for kind in KINDS:
        worst = max(slowest(data), key=lambda r: r[f"{kind}_max_us"], default=None)
        note = (
            T(
                "audio.driver_latency.note.worst_hypervisor"
                if data["hypervisor"]
                else "audio.driver_latency.note.worst",
                driver=driver_name(worst),
                longest=worst[f"{kind}_max_us"],
            )
            if worst and worst[f"{kind}_max_us"] > 0
            else ""
        )
        out.append(
            Metric.of(
                f"{kind}_window_max_us",
                T(f"audio.driver_latency.metric.{kind}_window_max", seconds=DRIVER_WINDOW_S),
                "us",
                Better.LOWER,
                data[f"{kind}_window_max_us"],
                note,
                series=True,
            )
        )
        out.append(
            Metric.of(
                f"{kind}_long_per_min",
                T(f"audio.driver_latency.metric.{kind}_long", limit=DRIVER_EXEC_WARN_US),
                "per_min",
                Better.LOWER,
                [n / window_min for n in data[f"{kind}_window_long"]],
                series=True,
            )
        )
    return out


def findings(data: Mapping[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    slow = [r for r in slowest(data) if max(r["dpc_max_us"], r["isr_max_us"]) > DRIVER_EXEC_WARN_US]
    over = list(data["over_us"])
    if DRIVER_EXEC_WARN_US not in over:  # the counts per driver are read at this limit
        raise ValueError(f"the probe counted over {over} us, not over {DRIVER_EXEC_WARN_US}")
    at = over.index(DRIVER_EXEC_WARN_US)
    if slow:
        host = str(slow[0]["name"]).lower() in DRIVER_HOST_MODULES
        out.append(
            Finding(
                "audio.driver_latency_high",
                Severity.WARNING,
                AREA,
                T(
                    "audio.driver_latency.finding.slow.message_host"
                    if host
                    else "audio.driver_latency.finding.slow.message",
                    driver=driver_name(slow[0]),
                ),
                evidence=T(
                    "audio.driver_latency.finding.slow.evidence",
                    limit=DRIVER_EXEC_WARN_US,
                    items=[
                        T(
                            "audio.driver_latency.evidence.driver",
                            driver=driver_name(r),
                            dpc_max=r["dpc_max_us"],
                            isr_max=r["isr_max_us"],
                            long=r["dpc_over"][at] + r["isr_over"][at],
                        )
                        for r in slow[:DRIVER_TABLE_ROWS]
                    ],
                ),
                recommendation=T("audio.driver_latency.finding.slow.recommendation"),
                source=T("audio.driver_latency.finding.slow.source", limit=DRIVER_EXEC_WARN_US),
            )
        )
    lost = int(data["events_lost"]) + int(data["realtime_buffers_lost"])
    if lost or data["invalid_events"]:
        out.append(
            Finding(
                "audio.driver_trace_partial",
                Severity.INFO,
                AREA,
                T("audio.driver_latency.finding.partial.message"),
                evidence=T(
                    "audio.driver_latency.finding.partial.evidence",
                    lost=data["events_lost"],
                    buffers=data["realtime_buffers_lost"],
                    invalid=data["invalid_events"],
                ),
                recommendation=T("audio.driver_latency.finding.partial.recommendation"),
                source=T("audio.driver_latency.finding.partial.source"),
            )
        )
    return out


def table(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "driver": driver_name(r),
            **{f"{k}_{f}": r[f"{k}_{f}"] for k in KINDS for f in ("count", "max_us", "over")},
        }
        for r in slowest(data)[:DRIVER_TABLE_ROWS]
    ]


def run(ctx: Context) -> Outcome:
    ctx.progress(T("audio.driver_latency.progress.run", seconds=ctx.param(DRIVER_TRACE_SECONDS)))
    data = _trace(ctx)  # the probe's own JSON stays in raw/driver_latency.json
    info: dict[str, Any] = {
        "drivers": table(data),
        "events_lost": data["events_lost"],
        "realtime_buffers_lost": data["realtime_buffers_lost"],
        "invalid_events": data["invalid_events"],
        "outside_windows": data["outside_windows"],  # before the first or after the last window
        "modules_truncated": data["modules_truncated"],  # their events are in the unknown row
        "hypervisor": data["hypervisor"],  # CPUID bit; None = not read on this CPU
        "dpc_max_us": max((r["dpc_max_us"] for r in data["drivers"]), default=None),
        "isr_max_us": max((r["isr_max_us"] for r in data["drivers"]), default=None),
        **{f"{k}_per_s": sum(data[f"{k}_window_count"]) / float(data["seconds"]) for k in KINDS},
        "workload": workload(data),
    }
    return Outcome(metrics=metrics(data), info=info, findings=findings(data))
