"""Pure logic of pcstate.processes: OS classification, per-app aggregation of process snapshots,
third-party services and the findings. No I/O: unit-tested on synthetic snapshots."""

from __future__ import annotations

import itertools
import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from benchsuite.core.i18n import T, Text, platform_text
from benchsuite.core.model import Finding, Severity
from benchsuite.domains.pcstate.common import (
    AREA,
    exe_from_command,
    is_microsoft,
    is_under,
    joined,
    norm,
    path_rules,
)
from benchsuite.parameters.pcstate import (
    APP_CPU_WARN_PCT,
    APP_IO_WARN_MBPS,
    APP_RAM_WARN_GB,
    BACKGROUND_CPU_WARN_PCT,
    BACKGROUND_RAM_WARN_PCT,
    IDLE_PROCESSES,
    WINDOWS_PSEUDO_PROCESSES,
)

THRESHOLD_SOURCE = T("pcstate.processes.finding.heavy_app.source")


@dataclass(frozen=True)
class ProcSample:
    """One process in one snapshot. None = the value could not be read (access denied)."""

    pid: int
    name: str
    exe: str | None
    cpu_s: float | None  # user + system CPU time since the process started
    private_bytes: int | None
    io_bytes: int | None  # read + write bytes since the process started


@dataclass(frozen=True)
class Snapshot:
    t: float  # monotonic seconds
    procs: Mapping[int, ProcSample]


@dataclass(frozen=True)
class AppUsage:
    app: str
    path: str | None
    is_os: bool | None  # None = not classifiable (executable path not readable)
    processes: int
    cpu_avg_pct: float | None
    cpu_peak_pct: float | None
    ram_avg_gb: float | None
    ram_peak_gb: float | None
    io_mbps: float | None
    gpu_pct: float | None = None


def classify(name: str, exe: str | None, os_name: str, os_roots: Sequence[str]) -> bool | None:
    """True = part of the OS (assumption: executable under the OS folders, or a pseudo-process)."""
    if os_name == "windows" and name.lower() in WINDOWS_PSEUDO_PROCESSES:
        return True
    if exe == "" and os_name == "linux":
        return True  # kernel threads have no executable
    if not exe:
        return None
    return is_under(exe, os_roots)


def app_key(sample: ProcSample) -> str:
    return (
        str(path_rules(sample.exe).basename(sample.exe)).lower()
        if sample.exe
        else sample.name.lower()
    )


def _rate(
    prev: Mapping[int, ProcSample],
    cur: Mapping[int, ProcSample],
    pids: set[int],
    field: str,
) -> float | None:
    """Sum of the counter increase of `pids` alive in both snapshots; None if none was readable."""
    total = 0.0
    seen = False
    for pid in pids:
        a, b = prev.get(pid), cur.get(pid)
        if a is None or b is None:
            continue
        va, vb = getattr(a, field), getattr(b, field)
        if va is None or vb is None:
            continue
        seen = True
        total += max(vb - va, 0)
    return total if seen else None


@dataclass(frozen=True)
class Series:
    """Values of a set of processes: CPU % and I/O bytes/s per interval, RAM and count per
    snapshot. Intervals or snapshots where nothing was readable are left out (not 0)."""

    cpu_pct: tuple[float, ...]
    io_bps: tuple[float, ...]
    ram_bytes: tuple[float, ...]
    counts: tuple[int, ...]


def series(snapshots: Sequence[Snapshot], pids: set[int], logical_cpus: int) -> Series:
    cpu, io, ram, counts = [], [], [], []
    for prev, cur in itertools.pairwise(snapshots):
        dt = cur.t - prev.t
        c = _rate(prev.procs, cur.procs, pids, "cpu_s")
        if c is not None:
            cpu.append(c / (dt * logical_cpus) * 100)
        i = _rate(prev.procs, cur.procs, pids, "io_bytes")
        if i is not None:
            io.append(i / dt)
    for snap in snapshots:
        present = [snap.procs[p] for p in pids if p in snap.procs]
        counts.append(len(present))
        values = [p.private_bytes for p in present if p.private_bytes is not None]
        if values:
            ram.append(float(sum(values)))
    return Series(tuple(cpu), tuple(io), tuple(ram), tuple(counts))


def aggregate(
    snapshots: Sequence[Snapshot],
    logical_cpus: int,
    os_name: str,
    os_roots: Sequence[str],
    excluded_pids: frozenset[int] = frozenset(),
) -> list[AppUsage]:
    """Per-app averages and peaks over the snapshot intervals, biggest CPU users first.

    CPU % is of the whole machine (all logical CPUs = 100%). A process that starts or ends
    between two snapshots contributes only to the intervals where it was seen at both ends.
    """
    if len(snapshots) < 2:
        raise ValueError("at least two snapshots are needed to measure rates")
    # The idle pseudo-process is free CPU time, not load: never listed.
    pids_by_app = {
        k: v for k, v in app_pids(snapshots, excluded_pids).items() if k not in IDLE_PROCESSES
    }
    path_of: dict[str, str | None] = {}
    name_of: dict[str, str] = {}
    for snap in snapshots:
        for s in snap.procs.values():
            key = app_key(s)
            path_of[key] = path_of.get(key) or s.exe
            name_of.setdefault(key, s.name)
    out = []
    for key, pids in pids_by_app.items():
        ser = series(snapshots, pids, logical_cpus)
        out.append(
            AppUsage(
                app=key,
                path=path_of[key],
                is_os=classify(name_of[key], path_of[key], os_name, os_roots),
                processes=max(ser.counts),
                cpu_avg_pct=statistics.fmean(ser.cpu_pct) if ser.cpu_pct else None,
                cpu_peak_pct=max(ser.cpu_pct) if ser.cpu_pct else None,
                ram_avg_gb=statistics.fmean(ser.ram_bytes) / 1e9 if ser.ram_bytes else None,
                ram_peak_gb=max(ser.ram_bytes) / 1e9 if ser.ram_bytes else None,
                io_mbps=statistics.fmean(ser.io_bps) / 1e6 if ser.io_bps else None,
            )
        )
    return sorted(out, key=lambda a: (a.cpu_avg_pct or 0.0, a.ram_avg_gb or 0.0), reverse=True)


def with_gpu(
    apps: Sequence[AppUsage], gpu_by_pid: Mapping[int, float], pids_by_app: Mapping[str, set[int]]
) -> list[AppUsage]:
    """Attach GPU % when the GPU counters were read: the sum over the app's processes that
    appear in the counters. An app none of whose processes appears keeps None (not measured,
    never 0: the counters list only processes that opened a GPU engine)."""
    out = []
    for a in apps:
        found = [gpu_by_pid[p] for p in pids_by_app.get(a.app, set()) if p in gpu_by_pid]
        out.append(replace(a, gpu_pct=sum(found) if found else None))
    return out


def app_pids(
    snapshots: Sequence[Snapshot], excluded_pids: frozenset[int] = frozenset()
) -> dict[str, set[int]]:
    out: dict[str, set[int]] = defaultdict(set)
    for snap in snapshots:
        for s in snap.procs.values():
            if s.pid not in excluded_pids:
                out[app_key(s)].add(s.pid)
    return dict(out)


@dataclass(frozen=True)
class ServiceInfo:
    name: str
    display_name: str
    binpath: str
    start_type: str
    status: str
    pid: int | None


def third_party_services(
    services: Sequence[ServiceInfo],
    os_roots: Sequence[str],
    publishers: Mapping[str, str | None],
) -> list[tuple[ServiceInfo, str, str | None]]:
    """Services whose program is outside the OS folders and not published by Microsoft.

    Assumption: a third-party DLL hosted by svchost.exe is not detected (its binpath is the
    Windows svchost); returns (service, exe, publisher).
    """
    out = []
    for svc in services:
        exe = exe_from_command(svc.binpath)
        if not exe or is_under(exe, os_roots):
            continue
        publisher = publishers.get(norm(exe))
        if is_microsoft(publisher):
            continue
        out.append((svc, exe, publisher))
    return out


def _num(value: float | None, digits: int = 1) -> float | Text:
    """A rounded number for a text parameter, or "n/a" when it was not readable."""
    return T("pcstate.common.not_available") if value is None else round(value, digits)


def not_evaluated(a: AppUsage) -> bool:
    """CPU, RAM and I/O all unreadable (access denied): the app cannot be judged either way."""
    return a.cpu_avg_pct is None and a.ram_avg_gb is None and a.io_mbps is None


def app_findings(
    apps: Sequence[AppUsage], publishers: Mapping[str, str | None], os_name: str
) -> list[Finding]:
    out = []
    unknown = [a for a in apps if not a.is_os and not_evaluated(a)]
    for a in apps:
        if a.is_os or not_evaluated(a):
            continue
        heavy_cpu = (a.cpu_avg_pct or 0.0) >= APP_CPU_WARN_PCT
        heavy_ram = (a.ram_avg_gb or 0.0) >= APP_RAM_WARN_GB
        heavy_io = (a.io_mbps or 0.0) >= APP_IO_WARN_MBPS
        if not (heavy_cpu or heavy_ram or heavy_io):
            continue
        publisher = publishers.get(norm(a.path)) if a.path else None
        what = []
        if heavy_cpu:
            what.append(T("pcstate.processes.finding.heavy_app.advice_cpu"))
        if heavy_ram:
            what.append(T("pcstate.processes.finding.heavy_app.advice_ram"))
        if heavy_io:
            what.append(T("pcstate.processes.finding.heavy_app.advice_io"))
        if not publisher:
            what.append(T("pcstate.processes.finding.heavy_app.advice_unknown_publisher"))
        what.append(platform_text("pcstate.processes.finding.heavy_app.advice_startup", os_name))
        out.append(
            Finding(
                "pcstate.heavy_app",
                Severity.WARNING,
                AREA,
                T(
                    "pcstate.processes.finding.heavy_app.message_unclassified"
                    if a.is_os is None
                    else "pcstate.processes.finding.heavy_app.message",
                    app=a.app,
                    processes=a.processes,
                ),
                evidence=T(
                    "pcstate.processes.finding.heavy_app.evidence",
                    cpu=_num(a.cpu_avg_pct),
                    cpu_peak=_num(a.cpu_peak_pct),
                    ram_gb=_num(a.ram_avg_gb, 2),
                    io=_num(a.io_mbps),
                    publisher=publisher or T("pcstate.common.unknown"),
                    path=a.path or T("pcstate.common.not_readable"),
                ),
                recommendation=joined(what),
                source=THRESHOLD_SOURCE,
            )
        )
    if unknown:
        out.append(
            Finding(
                "pcstate.apps_not_evaluated",
                Severity.INFO,
                AREA,
                T("pcstate.processes.finding.not_evaluated.message", count=len(unknown)),
                evidence=", ".join(a.app for a in unknown[:12]),
                recommendation=T("pcstate.processes.finding.not_evaluated.recommendation"),
                source=T("pcstate.processes.finding.not_evaluated.source"),
            )
        )
    return out


def background_findings(
    cpu_pct: float, ram_gb: float, total_ram_gb: float, n_apps: int
) -> list[Finding]:
    ram_pct = ram_gb / total_ram_gb * 100 if total_ram_gb else 0.0
    if cpu_pct < BACKGROUND_CPU_WARN_PCT and ram_pct < BACKGROUND_RAM_WARN_PCT:
        return []
    return [
        Finding(
            "pcstate.background_load",
            Severity.WARNING,
            AREA,
            T(
                "pcstate.processes.finding.background_load.message",
                apps=n_apps,
                cpu=cpu_pct,
                ram_gb=ram_gb,
                ram_pct=ram_pct,
            ),
            evidence=T(
                "pcstate.processes.finding.background_load.evidence",
                cpu=BACKGROUND_CPU_WARN_PCT,
                ram=BACKGROUND_RAM_WARN_PCT,
            ),
            recommendation=T("pcstate.processes.finding.background_load.recommendation"),
            source=T("pcstate.processes.finding.background_load.source"),
        )
    ]
