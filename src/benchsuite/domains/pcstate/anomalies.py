"""pcstate.anomalies: running programs and Windows settings that deserve a look (possible
parasites, miners, unwanted changes). Read-only and local: nothing is stopped, changed or sent
anywhere. It is a list of facts to check, not an antivirus."""

from __future__ import annotations

import hashlib
import os
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import psutil

from benchsuite.core import proc, signatures
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.pcstate import startup
from benchsuite.domains.pcstate.anomalies_logic import (
    Process,
    Suspect,
    setting_findings,
    suspects,
)
from benchsuite.domains.pcstate.common import AREA, NATIVE, collection_finding
from benchsuite.domains.pcstate.processes import own_tree
from benchsuite.parameters.anomalies import CPU_SAMPLE_S, MAX_LISTED, TAMPER_TIMEOUT_S

_GONE = (psutil.NoSuchProcess, psutil.ZombieProcess)


def _exposed_ports(errors: list[str]) -> dict[int, tuple[int, ...]]:
    """Listening ports other machines can reach, by process."""
    try:
        connections = psutil.net_connections("inet")
    except (psutil.AccessDenied, OSError) as exc:
        errors.append(f"listening ports: {exc}")
        return {}
    out: dict[int, set[int]] = {}
    for c in connections:
        local = c.status == psutil.CONN_LISTEN and c.laddr
        if local and c.pid and not c.laddr.ip.startswith(("127.", "::1")):
            out.setdefault(c.pid, set()).add(c.laddr.port)
    return {pid: tuple(sorted(ports)) for pid, ports in out.items()}


def _cpu_shares(seconds: float) -> dict[int, float]:
    """CPU % of the whole machine, by process, over a short window."""
    running = list(psutil.process_iter())
    for p in running:
        _quietly_cpu(p)
    time.sleep(seconds)
    cores = psutil.cpu_count() or 1
    shares = {p.pid: _quietly_cpu(p) for p in running}
    return {pid: value / cores for pid, value in shares.items() if value is not None}


def _quietly_cpu(p: psutil.Process) -> float | None:
    try:
        return float(p.cpu_percent(None))
    except (psutil.AccessDenied, *_GONE):
        return None  # unknown, not zero


def collect(seconds: float, errors: list[str]) -> tuple[list[Process], int]:
    """Running processes except this program's; and how many hide their path or command."""
    ports, shares, skip = _exposed_ports(errors), _cpu_shares(seconds), own_tree()
    names = {p.pid: p.info["name"] for p in psutil.process_iter(["name"])}
    out, hidden = [], 0
    for p in psutil.process_iter(["name", "exe", "ppid"]):
        if p.pid in skip or p.pid == 0:
            continue
        exe = p.info["exe"] or None
        try:
            command = " ".join(p.cmdline())
        except _GONE:
            continue
        except (psutil.AccessDenied, OSError):
            command = ""
            hidden += 1
        out.append(
            Process(
                pid=p.pid,
                name=p.info["name"] or "",
                exe=exe,
                parent=names.get(p.info["ppid"]),
                command=command,
                cpu_pct=shares.get(p.pid),
                exe_exists=_exists(exe),
                listens_on=ports.get(p.pid, ()),
            )
        )
    return out, hidden


def _exists(exe: str | None) -> bool | None:
    if not exe or not os.path.isabs(exe):
        return None
    if exe.endswith(" (deleted)"):  # Linux /proc/<pid>/exe of a removed file
        return False
    try:
        os.stat(exe)
    except FileNotFoundError:
        return False
    except OSError:
        return None  # protected folder: unknown
    return True


def _sha256(exe: str | None) -> str | None:
    """Fingerprint of a listed program, for the user to look up; never sent by this program."""
    if not exe:
        return None
    try:
        with Path(exe).open("rb") as fh:
            return hashlib.file_digest(fh, "sha256").hexdigest()
    except OSError:
        return None


def _suspect_finding(s: Suspect) -> Finding:
    p = s.process
    details = T(
        "pcstate.anomalies.process.evidence",
        pid=p.pid,
        path=p.exe or "?",
        parent=p.parent or "?",
        signer=p.signer or T("pcstate.anomalies.no_signer"),
    )
    reasons = [x.text for x in s.signals]
    return Finding(
        "pcstate.suspicious_process",
        s.severity,
        AREA,
        T("pcstate.anomalies.process.message", name=p.name, reasons=reasons),
        evidence=details,
        recommendation=T("pcstate.anomalies.process.recommendation"),
        source=T("pcstate.anomalies.process.source"),
    )


def _row(s: Suspect) -> dict[str, Any]:
    p = s.process
    return {
        "name": p.name,
        "reasons": [x.text for x in s.signals],
        "path": p.exe,
        "signer": p.signer,
        "parent": p.parent,
        "pid": p.pid,
        "sha256": _sha256(p.exe),
    }


def run(ctx: Context) -> Outcome:
    errors: list[str] = []
    ctx.progress(T("pcstate.anomalies.progress.processes"))
    processes, hidden = collect(ctx.param(CPU_SAMPLE_S), errors)
    windows = sys.platform == "win32"
    windows_dir = os.environ.get("SYSTEMROOT", "C:\\Windows")
    settings: list[Finding] = []
    if windows:
        ctx.progress(T("pcstate.anomalies.progress.signatures"))
        exes = [p.exe for p in processes if p.exe]
        signed, problems = signatures.read(exes, ctx.work_dir, ctx.raw_dir)
        started, startup_errors = startup.startup_exes(ctx)
        at_boot = {exe.lower() for exe in started}
        problems += startup_errors
        processes = [
            replace(
                p,
                signature=s.status if (s := signed.get((p.exe or "").lower())) else None,
                signer=s.signer if s else None,
                autostart=(p.exe or "").lower() in at_boot,
            )
            for p in processes
        ]
        raw = proc.powershell_json(
            NATIVE / "pcstate_tamper.ps1",
            timeout_s=TAMPER_TIMEOUT_S,
            log_to=ctx.raw_dir / "tamper.log",
        )
        errors += [*problems, *map(str, proc.as_list(raw.get("collection_errors")))]
        settings = setting_findings(raw, windows_dir)
    found = suspects(processes, windows=windows, windows_dir=windows_dir)
    unsigned = {p.exe for p in processes if p.signature == signatures.NOT_SIGNED}
    metrics = [
        Metric.of(
            "to_check",
            T("pcstate.anomalies.metric.to_check"),
            "count",
            Better.LOWER,
            len({(s.process.exe or s.process.name).lower() for s in found}),
            note=T("pcstate.anomalies.metric.to_check_note"),
        )
    ]
    if any(p.signature for p in processes):  # signatures really read, not all failed
        metrics.append(
            Metric.of(
                "unsigned_programs",
                T("pcstate.anomalies.metric.unsigned"),
                "count",
                Better.INFO,
                len(unsigned),
            )
        )
    warnings = [s for s in found if s.severity is not Severity.INFO]
    findings = [*map(_suspect_finding, warnings[:MAX_LISTED]), *settings]
    findings += collection_finding("pcstate.anomalies", errors, admin_hint=hidden > 0)
    return Outcome(
        metrics=metrics,
        info={
            "processes_checked": len(processes),
            "command_not_readable": hidden,
            "unsigned_paths": sorted(p for p in unsigned if p)[:MAX_LISTED],
            "to_check": [_row(s) for s in found[:MAX_LISTED]],
        },
        findings=findings,
    )
