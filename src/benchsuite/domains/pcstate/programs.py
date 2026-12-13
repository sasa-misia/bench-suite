"""pcstate.programs: installed programs, their size and the evidence of their last use, so the
user can decide what to uninstall. Read-only: nothing is uninstalled or changed."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime
from typing import Any

import psutil

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import BenchUnsupported, Better, Finding, Metric, Outcome, Severity
from benchsuite.core.proc import as_list
from benchsuite.domains.pcstate.common import (
    AREA,
    NATIVE,
    collection_finding,
    gb,
    joined,
    os_dirs,
    path_rules,
)
from benchsuite.domains.pcstate.installed import InstalledProgram, read_uninstall
from benchsuite.domains.pcstate.programs_logic import (
    DEPENDENCY,
    ProgramView,
    Usage,
    broad_folders,
    is_candidate,
    program_folder,
    usage_for,
    verdict,
)
from benchsuite.domains.pcstate.scan import Limits, walk_size
from benchsuite.domains.pcstate.startup import startup_exes
from benchsuite.domains.pcstate.userassist import read_prefetch, read_userassist
from benchsuite.parameters.pcstate import (
    PROGRAM_EXE_DEPTH,
    PROGRAM_SCAN_MAX_ENTRIES,
    PROGRAMS_BUDGET_S,
    PROGRAMS_TIMEOUT_S,
    TOP_UNUSED_N,
    UNUSED_DAYS,
    UNUSED_WARN_GB,
)

KB = 1024  # EstimatedSize is in KiB (Windows Installer: "estimated size ... in KB")
HEURISTIC = T("pcstate.programs.heuristic")


def _store_programs(ctx: Context, errors: list[str]) -> list[tuple[InstalledProgram, str]]:
    data = proc.powershell_json(
        NATIVE / "pcstate_programs.ps1",
        timeout_s=PROGRAMS_TIMEOUT_S,
        log_to=ctx.raw_dir / "pcstate_programs.log",
    )
    errors += as_list(data.get("collection_errors"))
    out = []
    for a in as_list(data.get("apps")):
        if a.get("non_removable"):
            continue  # part of Windows: cannot be uninstalled
        publisher = (a.get("publisher") or "").split(",")[0].removeprefix("CN=") or None
        program = InstalledProgram(
            a["name"],
            publisher,
            a.get("version"),
            None,
            None,
            a.get("location"),
            None,
            "Store",
            a["family"],
        )
        out.append((program, a["family"]))
    return out


def _view(
    p: InstalledProgram,
    family: str | None,
    roots: tuple[str, ...],
    broad: frozenset[str],
    deadline: float,
    max_entries: int,
) -> ProgramView:
    folder = p.location if family else program_folder(p, roots, broad)
    exes: set[str] = set()
    newest = 0.0

    def visit(path: str, st: os.stat_result) -> None:
        nonlocal newest
        if path.lower().endswith(".exe"):
            exes.add(path_rules(path).basename(path).lower())
            newest = max(newest, st.st_mtime)

    size_bytes = p.size_kb * KB if p.size_kb else None
    source: UserText = (
        T("pcstate.programs.size_source.registry")
        if size_bytes
        else T("pcstate.common.not_available")
    )
    left = deadline - time.monotonic()
    scanned = False
    if folder and left > 0:
        depth = PROGRAM_EXE_DEPTH if size_bytes else None  # full walk only when size is needed
        res = walk_size(folder, Limits(max_entries, left, depth), visit)
        # Without a complete walk, "no executable" would be a guess: only exes found count.
        scanned = res.exists and res.root_readable and (res.complete or bool(exes))
        if size_bytes is None and res.exists and res.known:
            size_bytes = res.bytes
            source = (
                T("pcstate.programs.size_source.measured_partial")
                if res.lower_bound
                else T("pcstate.programs.size_source.measured")
            )
    elif folder and size_bytes is None:
        source = T("pcstate.programs.size_source.not_scanned")
    modified = datetime.fromtimestamp(newest, tz=UTC) if newest else None
    return ProgramView(p, family, folder, size_bytes, source, frozenset(exes), modified, scanned)


def _row(v: ProgramView, u: Usage, state: Text) -> dict[str, Any]:
    flags = [
        f
        for f, on in (
            (T("pcstate.programs.signal.startup"), u.at_startup),
            (T("pcstate.programs.signal.running"), u.running),
        )
        if on
    ]
    return {
        "program": v.program.name,
        "publisher": v.program.publisher,
        "size_gb": round(v.size_bytes / 1e9, 2) if v.size_bytes is not None else None,
        "status": state,
        "last_used": u.last_used.date().isoformat() if u.last_used else None,
        "usage_source": u.source,
        "signals": joined(flags) or None,
        "installed": v.program.install_date,
        "type": "Store" if v.store_family else "Win32",
    }


def _findings(
    cands: list[tuple[ProgramView, Usage, Text]], total_bytes: int, days: int
) -> list[Finding]:
    if not cands:
        return []
    size_gb = total_bytes / 1e9
    return [
        Finding(
            "pcstate.unused_programs",
            Severity.WARNING if size_gb >= UNUSED_WARN_GB else Severity.INFO,
            AREA,
            T(
                "pcstate.programs.finding.unused.message",
                count=len(cands),
                days=days,
                size_gb=size_gb,
            ),
            evidence=joined(
                [
                    T(
                        "pcstate.programs.finding.unused.item",
                        name=v.program.name,
                        size_gb=gb(v.size_bytes or 0),
                        state=s,
                    )
                    for v, _u, s in cands[:TOP_UNUSED_N]
                ]
            ),
            recommendation=T("pcstate.programs.finding.unused.recommendation"),
            source=T("pcstate.programs.finding.unused.source", heuristic=HEURISTIC, days=days),
        )
    ]


def run(ctx: Context) -> Outcome:
    if ctx.platform.os != "windows":
        raise BenchUnsupported(T("pcstate.programs.unsupported"))
    errors: list[str] = []
    programs, reg_errors = read_uninstall()
    errors += reg_errors
    entries: list[tuple[InstalledProgram, str | None]] = [(p, None) for p in programs]
    entries += _store_programs(ctx, errors)
    userassist, ua_errors = read_userassist()
    prefetch, pf_errors = read_prefetch()
    startup, st_errors = startup_exes(ctx)
    errors += ua_errors + pf_errors + st_errors
    running = [p.info.get("exe") or "" for p in psutil.process_iter(["exe"])]
    roots, broad = os_dirs("windows"), broad_folders()
    deadline = time.monotonic() + ctx.param(PROGRAMS_BUDGET_S)
    max_entries = ctx.param(PROGRAM_SCAN_MAX_ENTRIES)
    days = ctx.param(UNUSED_DAYS)
    now = datetime.now(tz=UTC)
    ctx.progress(T("pcstate.programs.progress.examining", count=len(entries)))
    judged = []
    for p, family in entries:
        view = _view(p, family, roots, broad, deadline, max_entries)
        usage = usage_for(view, userassist, prefetch, running, startup, now)
        judged.append((view, usage, verdict(view, usage, now, days)))
    cands = sorted((j for j in judged if is_candidate(j[2])), key=lambda j: -(j[0].size_bytes or 0))
    rest = sorted(
        (j for j in judged if not is_candidate(j[2])), key=lambda j: -(j[0].size_bytes or 0)
    )
    sized = [v.size_bytes for v, _u, _s in judged if v.size_bytes is not None]
    unsized = len(judged) - len(sized)
    cand_bytes = sum(v.size_bytes or 0 for v, _u, _s in cands)
    size_note: UserText = T("pcstate.programs.metric.size_note", count=unsized) if unsized else ""
    metrics = [
        Metric.of(
            "programs_count",
            T("pcstate.programs.metric.programs_count"),
            "count",
            Better.INFO,
            len(judged),
        ),
        Metric.of(
            "programs_size_gb",
            T("pcstate.programs.metric.programs_size_gb"),
            "GB",
            Better.INFO,
            gb(sum(sized)),
            size_note,
        ),
        Metric.of(
            "unused_programs",
            T("pcstate.programs.metric.unused_programs", days=days),
            "count",
            Better.LOWER,
            len(cands),
            T("pcstate.programs.metric.heuristic_note"),
        ),
        Metric.of(
            "unused_programs_gb",
            T("pcstate.programs.metric.unused_programs_gb", days=days),
            "GB",
            Better.LOWER,
            gb(cand_bytes),
            T("pcstate.programs.metric.heuristic_note"),
        ),
    ]
    findings = _findings(cands, cand_bytes, days)
    if pf_errors:
        findings.append(
            Finding(
                "pcstate.prefetch_denied",
                Severity.INFO,
                AREA,
                T("pcstate.programs.finding.prefetch_denied.message"),
                evidence=pf_errors[0],
                recommendation=T("pcstate.programs.finding.prefetch_denied.recommendation"),
                source=T("pcstate.programs.finding.prefetch_denied.source"),
            )
        )
    findings += collection_finding(
        "pcstate.programs", [e for e in errors if e not in pf_errors], not ctx.platform.is_admin
    )
    info: dict[str, Any] = {
        "programs": [_row(*j) for j in cands + rest],
        "heuristic": HEURISTIC,
        "dependencies": T("pcstate.programs.info.dependencies", label=DEPENDENCY),
        "userassist_entries": len(userassist),
        "prefetch_entries": len(prefetch)
        if not pf_errors
        else T("pcstate.programs.info.prefetch_unreadable"),
        "sizes": T("pcstate.programs.info.sizes"),
        "workload": {
            "unused_days": days,
            "budget_s": ctx.param(PROGRAMS_BUDGET_S),
            "max_entries": max_entries,
        },
    }
    return Outcome(metrics=metrics, info=info, findings=findings)
