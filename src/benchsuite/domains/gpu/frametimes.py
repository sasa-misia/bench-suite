"""gpu.frametimes (opt-in): frame times of a game the user is playing, captured with PresentMon.

PresentMon reads the Windows ETW present events: it needs administrator rights or membership
of the "Performance Log Users" group. Without them PresentMon alone is started with the Windows
administrator prompt (`core.elevate`); No on the prompt skips the benchmark with the reason.
"""

from __future__ import annotations

from pathlib import Path

import psutil

from benchsuite.core import elevate, proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import BenchSkipped, Better, Metric, Outcome
from benchsuite.domains.gpu import presentmon
from benchsuite.domains.gpu.frames import frame_stats, stats_metrics
from benchsuite.parameters.gpu import (
    CAPTURE_SECONDS,
    PERFORMANCE_LOG_USERS_SID,
    PRESENTMON_GRACE_S,
    PRESENTMON_SESSION,
)

TOOL = "presentmon"
MEDIAN_TITLES = {
    "display_latency_ms": T("gpu.frametimes.metric.display_latency_ms"),
    "pc_latency_ms": T("gpu.frametimes.metric.pc_latency_ms"),
    "gpu_busy_ms": T("gpu.frametimes.metric.gpu_busy_ms"),
    "cpu_busy_ms": T("gpu.frametimes.metric.cpu_busy_ms"),
}
ERROR_TAIL_CHARS = 400
PERMISSION_HINTS = (
    "access denied",
    "accesso negato",  # PresentMon prints the localized Windows error text (it-IT)
    "administrator",
    "elevat",
    "performance log users",
    "0x5",
)


def process_name(raw: str) -> str:
    name = raw.strip()
    return name if name.lower().endswith(".exe") else f"{name}.exe"


def _running(name: str) -> bool:
    return any(
        (p.info.get("name") or "").lower() == name.lower() for p in psutil.process_iter(["name"])
    )


def _may_trace(ctx: Context) -> bool:
    if ctx.platform.is_admin:
        return True
    groups = proc.run(["whoami", "/groups"], check=False).stdout
    return PERFORMANCE_LOG_USERS_SID in groups


def run(ctx: Context) -> Outcome:
    name = process_name(ctx.options.game_process)
    if not _running(name):
        raise BenchSkipped(T("gpu.frametimes.skip.not_running", process=name))
    seconds = ctx.options.capture_seconds or ctx.param(CAPTURE_SECONDS)
    csv_path = ctx.raw_dir / "presentmon.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    ctx.progress(T("gpu.frametimes.progress.capture", process=name, seconds=seconds))
    args = [
        "--process_name", name,
        "--output_file", str(csv_path),
        "--timed", str(round(seconds)),
        "--terminate_after_timed",
        "--no_console_stats",
        "--session_name", PRESENTMON_SESSION,
        "--stop_existing_session",
    ]  # fmt: skip
    if _may_trace(ctx):
        _capture(ctx, args, seconds)
    else:
        code = elevate.run_as_admin(
            ctx.tools.path(TOOL),
            args,
            is_admin=False,
            purpose=T("gpu.frametimes.purpose", process=name, seconds=seconds),
            say=ctx.progress,
            timeout_s=seconds + PRESENTMON_GRACE_S,
            log_to=ctx.raw_dir / "presentmon.log",
        )
        if code != 0:
            raise proc.ProcessError(f"PresentMon (as administrator) exited with {code}")
    return outcome_from_csv(csv_path, seconds)


def _capture(ctx: Context, args: list[str], seconds: float) -> None:
    """PresentMon with this user's own rights (administrator or Performance Log Users)."""
    result = proc.run(
        [ctx.tools.path(TOOL), *args],
        timeout_s=seconds + PRESENTMON_GRACE_S,
        log_to=ctx.raw_dir / "presentmon.log",
        check=False,
    )
    output = (result.stdout + result.stderr).lower()
    if result.returncode != 0 and any(h in output for h in PERMISSION_HINTS):
        raise BenchSkipped(
            T(
                "gpu.frametimes.skip.permissions",
                code=result.returncode,
                fix=T("gpu.frametimes.fix_etw"),
            )
        )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip()[-ERROR_TAIL_CHARS:]
        raise proc.ProcessError(f"PresentMon exited with {result.returncode}: {tail}")


def outcome_from_csv(csv_path: Path, seconds: float) -> Outcome:
    if not csv_path.is_file():
        raise BenchSkipped(T("gpu.frametimes.skip.no_csv"))
    try:
        cap = presentmon.parse(csv_path)
    except presentmon.PresentMonError as exc:
        raise BenchSkipped(T("gpu.frametimes.skip.capture", reason=exc.args[0])) from exc
    stats = frame_stats(cap.frame_ms)
    note = T(
        "gpu.frametimes.note.capture",
        application=cap.application,
        runtime=cap.runtime,
        present_mode=cap.present_mode,
        column=cap.frame_column,
    )
    label = cap.application or T("gpu.frametimes.label.game")
    metrics = stats_metrics("game", label, [stats], note)
    for key, title in MEDIAN_TITLES.items():
        if key in cap.medians:
            metrics.append(
                Metric.of(
                    key,
                    title,
                    "ms",
                    Better.LOWER,
                    cap.medians[key],
                    note,
                )
            )
    info = {
        "application": cap.application,
        "runtime": cap.runtime,
        "present_mode": cap.present_mode,
        "sync_interval": cap.sync_interval,
        "capture_seconds": seconds,
        "frames": stats.frames,
        "rows_total": cap.rows_total,
        "rows_used": cap.rows_used,
        "rows_other_chains": cap.rows_other_chains,
        "rows_invalid": cap.rows_invalid,
        "rows_dropped_pct": round(cap.dropped_pct, 1),
        "medians_ms": cap.medians,
        "workload": {"application": cap.application, "capture_seconds": seconds},
    }
    return Outcome(metrics=metrics, info=info)
