"""pcstate.processes: which non-OS apps and services use CPU, RAM, disk I/O and GPU right now.

Read-only: processes are observed with psutil, never stopped or changed.
"""

from __future__ import annotations

import statistics
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, TypeVar

import psutil

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.core.proc import as_list
from benchsuite.domains.pcstate.common import (
    AREA,
    NATIVE,
    collection_finding,
    exe_from_command,
    file_publishers,
    norm,
    os_dirs,
)
from benchsuite.domains.pcstate.process_logic import (
    AppUsage,
    ProcSample,
    Series,
    ServiceInfo,
    Snapshot,
    aggregate,
    app_findings,
    app_pids,
    background_findings,
    series,
    third_party_services,
    with_gpu,
)
from benchsuite.parameters.pcstate import (
    GPU_TIMEOUT_EXTRA_S,
    PROC_SNAPSHOTS,
    PROC_TOP_N,
    PROC_WINDOW_S,
)

R = TypeVar("R")
_GONE = (psutil.NoSuchProcess, psutil.ZombieProcess)
MEMORY_NOTE = {
    "windows": T("pcstate.processes.memory.windows"),
    "linux": T("pcstate.processes.memory.rss"),
    "darwin": T("pcstate.processes.memory.rss"),
}


def _read(
    fn: Callable[[psutil.Process], R], p: psutil.Process, denied: dict[str, int], what: str
) -> R | None:
    try:
        return fn(p)
    except psutil.AccessDenied:
        denied[what] = denied.get(what, 0) + 1
        return None
    except (*_GONE, AttributeError, NotImplementedError):
        return None  # ended meanwhile, or counter missing on this OS (io on macOS)


def _memory(p: psutil.Process) -> int:
    mem = p.memory_info()
    return int(getattr(mem, "private", mem.rss))


def _io(p: psutil.Process) -> int:
    c = p.io_counters()
    return int(c.read_bytes + c.write_bytes)


def _cpu(p: psutil.Process) -> float:
    t = p.cpu_times()
    return float(t.user + t.system)


def take_snapshot(denied: dict[str, int]) -> Snapshot:
    procs = {}
    t = time.monotonic()
    for p in psutil.process_iter(["name", "exe"]):
        try:
            name = p.info["name"] or ""
            exe = p.info["exe"]
        except _GONE:
            continue
        with p.oneshot():  # one system query per process instead of one per counter
            procs[p.pid] = ProcSample(
                p.pid,
                name,
                exe,
                _read(_cpu, p, denied, "cpu"),
                _read(_memory, p, denied, "memory"),
                _read(_io, p, denied, "io"),
            )
    return Snapshot(t, procs)


def own_tree() -> set[int]:
    """This benchmark's process and its children (PowerShell probes): never reported."""
    me = psutil.Process()
    try:
        return {me.pid, *(c.pid for c in me.children(recursive=True))}
    except _GONE:
        return {me.pid}


def list_services() -> tuple[list[ServiceInfo], list[str]]:
    """Windows services (psutil.win_service_iter); errors per service are returned, not hidden."""
    if sys.platform != "win32":
        return [], []
    out, errors = [], []
    for svc in psutil.win_service_iter():
        try:
            d = svc.as_dict()
        except (psutil.AccessDenied, psutil.NoSuchProcess, OSError) as exc:
            errors.append(f"service {svc.name()}: {exc}")
            continue
        out.append(
            ServiceInfo(
                d["name"],
                d["display_name"],
                d["binpath"] or "",
                d["start_type"],
                d["status"],
                d["pid"],
            )
        )
    return out, errors


def _service_private_mb(pid: int | None) -> float | None:
    if not pid:
        return None
    try:
        return round(_memory(psutil.Process(pid)) / 1e6, 1)
    except (psutil.AccessDenied, *_GONE):
        return None


def _gpu_future(pool: ThreadPoolExecutor, ctx: Context, seconds: float) -> Future[Any] | None:
    if ctx.platform.os != "windows":
        return None
    return pool.submit(
        proc.powershell_json,
        NATIVE / "pcstate_gpu.ps1",
        ["-Seconds", f"{seconds:.1f}"],
        timeout_s=seconds + GPU_TIMEOUT_EXTRA_S,
        log_to=ctx.raw_dir / "pcstate_gpu.log",
    )


APP_CLASS = {
    True: T("pcstate.processes.class.system"),
    False: T("pcstate.processes.class.app"),
    None: T("pcstate.processes.class.unclassified"),
}


def _app_row(a: AppUsage, publishers: dict[str, str | None]) -> dict[str, Any]:
    def r(v: float | None, d: int = 1) -> float | None:
        return None if v is None else round(v, d)

    return {
        "app": a.app,
        "app_class": APP_CLASS[a.is_os],
        "processes": a.processes,
        "cpu_avg_pct": r(a.cpu_avg_pct),
        "cpu_peak_pct": r(a.cpu_peak_pct),
        "ram_gb": r(a.ram_avg_gb, 2),
        "io_mb_s": r(a.io_mbps, 2),
        "gpu_pct": r(a.gpu_pct),
        "publisher": publishers.get(norm(a.path)) if a.path else None,
        "path": a.path,
    }


def _observe(
    ctx: Context, window: float, n: int, errors: list[str], denied: dict[str, int]
) -> tuple[list[Snapshot], frozenset[int], dict[int, float]]:
    """Snapshots over the window; GPU counters are read in parallel over the same window."""
    excluded: set[int] = set()
    snaps = []
    gpu: dict[int, float] = {}
    with ThreadPoolExecutor(max_workers=1) as pool:
        gpu_job = _gpu_future(pool, ctx, window)
        ctx.progress(T("pcstate.processes.progress.observing", seconds=window))
        start = time.monotonic()
        for i in range(n):
            # Fixed schedule: a slow snapshot (hundreds of processes) shortens the next sleep.
            time.sleep(max(0.0, start + i * window / (n - 1) - time.monotonic()))
            excluded |= own_tree()
            snaps.append(take_snapshot(denied))
        if gpu_job is not None:
            try:
                data = gpu_job.result()
                gpu = {int(k): float(v) for k, v in (data.get("pids") or {}).items()}
                errors += as_list(data.get("collection_errors"))
            except proc.ProcessError as exc:
                errors.append(f"gpu_per_process: {exc}")
    excluded |= own_tree()
    return snaps, frozenset(excluded), gpu


def _metrics(bg: Series, n_apps: int, note: Text, os_name: str) -> list[Metric]:
    out = [
        Metric.of(
            "background_apps",
            T("pcstate.processes.metric.background_apps"),
            "count",
            Better.LOWER,
            n_apps,
        )
    ]
    if bg.cpu_pct:
        out.append(
            Metric.of(
                "background_cpu_pct",
                T("pcstate.processes.metric.background_cpu_pct"),
                "%",
                Better.LOWER,
                list(bg.cpu_pct),
                note,
            )
        )
    if bg.ram_bytes:
        out.append(
            Metric.of(
                "background_ram_gb",
                T("pcstate.processes.metric.background_ram_gb"),
                "GB",
                Better.LOWER,
                [v / 1e9 for v in bg.ram_bytes],
                MEMORY_NOTE[os_name],
            )
        )
    return out


def _service_rows(
    services: list[ServiceInfo], roots: tuple[str, ...], publishers: dict[str, str | None]
) -> list[dict[str, Any]]:
    rows = [
        {
            "service": s.name,
            "name": s.display_name,
            "start_type": s.start_type,
            "ram_mb": _service_private_mb(s.pid),
            "publisher": pub,
            "path": exe,
        }
        for s, exe, pub in third_party_services(services, roots, publishers)
        if s.status == "running"
    ]
    return sorted(rows, key=lambda r: -(r["ram_mb"] or 0.0))


def _unclassified(unknown: list[AppUsage]) -> list[Finding]:
    if not unknown:
        return []
    return [
        Finding(
            "pcstate.unclassified_processes",
            Severity.INFO,
            AREA,
            T("pcstate.processes.finding.unclassified.message", count=len(unknown)),
            evidence=", ".join(a.app for a in unknown[:12]),
            recommendation=T("pcstate.processes.finding.unclassified.recommendation"),
            source=T("pcstate.processes.finding.unclassified.source"),
        )
    ]


def run(ctx: Context) -> Outcome:
    window = ctx.param(PROC_WINDOW_S)
    roots = os_dirs(ctx.platform.os)
    denied: dict[str, int] = {}
    errors: list[str] = []
    snaps, excluded, gpu = _observe(ctx, window, ctx.param(PROC_SNAPSHOTS), errors, denied)
    apps = aggregate(snaps, ctx.platform.logical_cpus, ctx.platform.os, roots, excluded)
    pids = app_pids(snaps, excluded)
    if gpu:
        apps = with_gpu(apps, gpu, pids)
    services, svc_errors = list_services()
    errors += svc_errors
    candidates = [a.path for a in apps if a.is_os is not True and a.path][: PROC_TOP_N * 2]
    svc_exes = [exe_from_command(s.binpath) or "" for s in services]
    meta = file_publishers([*candidates, *svc_exes], ctx.work_dir, ctx.raw_dir)
    publishers: dict[str, str | None] = meta["publishers"]
    errors += meta["errors"]

    non_os = [a for a in apps if a.is_os is False]
    bg = series(snaps, set().union(*(pids[a.app] for a in non_os)), ctx.platform.logical_cpus)
    note = T("pcstate.processes.metric.cpu_note", snapshots=len(snaps), seconds=window)
    findings: list[Finding] = app_findings(apps, publishers, ctx.platform.os)
    if bg.cpu_pct and bg.ram_bytes:
        findings += background_findings(
            statistics.fmean(bg.cpu_pct),
            statistics.fmean(bg.ram_bytes) / 1e9,
            psutil.virtual_memory().total / 1e9,
            len(non_os),
        )
    if denied:
        errors.append("access denied: " + ", ".join(f"{k} x{v}" for k, v in denied.items()))
    findings += collection_finding("pcstate.processes", errors, not ctx.platform.is_admin)
    findings += _unclassified([a for a in apps if a.is_os is None])
    info: dict[str, Any] = {
        "cpu_convention": T("pcstate.processes.info.cpu_convention"),
        "memory": MEMORY_NOTE[ctx.platform.os],
        "system_rule": T("pcstate.processes.info.system_rule", roots=list(roots)),
        "excluded_processes": T("pcstate.processes.info.excluded", pids=len(excluded)),
        "gpu": T("pcstate.processes.info.gpu_read")
        if gpu
        else T("pcstate.processes.info.gpu_unavailable"),
        "top_apps": [_app_row(a, publishers) for a in apps if a.is_os is not True][:PROC_TOP_N],
        "top_system_apps": [_app_row(a, publishers) for a in apps if a.is_os][: PROC_TOP_N // 2],
        "workload": {"window_s": window, "snapshots": ctx.param(PROC_SNAPSHOTS)},
    }
    services_rows = _service_rows(services, roots, publishers)
    if services_rows:
        info["running_third_party_services"] = services_rows
    return Outcome(
        metrics=_metrics(bg, len(non_os), note, ctx.platform.os), info=info, findings=findings
    )
