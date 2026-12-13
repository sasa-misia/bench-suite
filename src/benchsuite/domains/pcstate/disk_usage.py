"""pcstate.disk_usage: space taken by junk, caches, possible leftovers and the biggest folders
of the user profile. Read-only: sizes are measured, nothing is deleted."""

from __future__ import annotations

import os
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import psutil

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.domains.pcstate.common import collection_finding, exe_from_command, expand, gb
from benchsuite.domains.pcstate.disk_categories import BY_OS, LEFTOVER_ROOTS, RECYCLE_BIN
from benchsuite.domains.pcstate.disk_logic import (
    Measured,
    category_findings,
    category_metrics,
    category_row,
    free_space_findings,
    leftover_findings,
    size_cell,
)
from benchsuite.domains.pcstate.installed import read_store_names, read_uninstall
from benchsuite.domains.pcstate.leftovers import RULE, candidates, program_tokens
from benchsuite.domains.pcstate.processes import list_services
from benchsuite.domains.pcstate.scan import Limits, SizeResult, describe, measure_paths, walk_size
from benchsuite.parameters.pcstate import (
    LEFTOVER_BUDGET_S,
    LEFTOVER_MIN_MB,
    PROFILE_BUDGET_S,
    PROFILE_DEPTH,
    PROFILE_MAX_ENTRIES,
    SCAN_MAX_ENTRIES,
    SCAN_MAX_SECONDS,
    STARTUP_TIMEOUT_S,
    TOP_FOLDERS_N,
    TOP_LEFTOVERS_N,
)


def _user_sid() -> str:
    whoami = expand("%SystemRoot%\\System32\\whoami.exe") or "whoami.exe"
    out = proc.run([whoami, "/user", "/fo", "csv", "/nh"], timeout_s=STARTUP_TIMEOUT_S).stdout
    return out.strip().split(",")[-1].strip().strip('"')


def _recycle_bin_paths(errors: list[str]) -> list[str]:
    """This user's Recycle Bin folder on every fixed drive (other users' are not readable)."""
    try:
        sid = _user_sid()
    except proc.ProcessError as exc:
        errors.append(f"recycle_bin_user_sid: {exc}")
        return []
    drives = [p.mountpoint for p in psutil.disk_partitions(all=False) if "fixed" in p.opts]
    return [os.path.join(d, "$Recycle.Bin", sid) for d in drives]


def _measure_categories(ctx: Context, errors: list[str]) -> list[Measured]:
    limits = Limits(ctx.param(SCAN_MAX_ENTRIES), ctx.param(SCAN_MAX_SECONDS))
    cats = list(BY_OS[ctx.platform.os])
    out = []
    for cat in cats:
        ctx.progress(T("pcstate.disk_usage.progress.category", category=cat.title))
        out.append(Measured(cat, measure_paths(cat.paths(), limits)))
    if ctx.platform.os == "windows":
        paths = _recycle_bin_paths(errors)
        if paths:
            out.append(Measured(RECYCLE_BIN, measure_paths(paths, limits)))
    for m in out:
        if m.size.exists and not m.size.known:
            errors.append(f"{m.category.id}: {m.size.first_error}")
    return out


def _in_use_paths(errors: list[str]) -> list[str]:
    """Programs that are running or registered as services: their folders are in use."""
    paths = []
    for p in psutil.process_iter(["exe"]):
        exe = p.info.get("exe")
        if exe:
            paths.append(exe)
    services, svc_errors = list_services()
    errors += svc_errors
    paths += [exe_from_command(s.binpath) or "" for s in services]
    return paths


def _top_level_folders(errors: list[str]) -> list[str]:
    out = []
    for raw in LEFTOVER_ROOTS:
        root = expand(raw)
        if not root or not os.path.isdir(root):
            continue
        try:
            with os.scandir(root) as it:
                out += [
                    e.path for e in it if e.is_dir(follow_symlinks=False) and not e.is_symlink()
                ]
        except OSError as exc:
            errors.append(f"{root}: {exc}")
    return out


@dataclass(frozen=True)
class Leftovers:
    """Possible leftovers: reported folders (biggest first), their total bytes (a minimum when
    `partial`), folders not measured in the time budget, folders that could not be read."""

    sized: list[SizeResult]
    total_bytes: int
    partial: bool
    not_measured: int
    unreadable: list[str]


def keep_leftover(size: SizeResult) -> bool:
    """A folder is reported when it reaches LEFTOVER_MIN_MB, or when its size is only a lower
    bound (capped walk, unreadable subfolders): a partial size below the minimum may be above
    it, so it is shown as "at least", never dropped. Unreadable roots are listed apart."""
    return size.bytes / 1e6 >= LEFTOVER_MIN_MB or (size.root_readable and size.lower_bound)


def _leftovers(ctx: Context, errors: list[str]) -> Leftovers:
    programs, reg_errors = read_uninstall()
    store, store_errors = read_store_names()
    errors += reg_errors + store_errors
    tokens = program_tokens(programs, store)
    found = candidates(_top_level_folders(errors), tokens, _in_use_paths(errors))
    deadline = time.monotonic() + ctx.param(LEFTOVER_BUDGET_S)
    max_entries, max_seconds = ctx.param(SCAN_MAX_ENTRIES), ctx.param(SCAN_MAX_SECONDS)
    sized: list[SizeResult] = []
    unreadable: list[str] = []
    skipped = 0
    for folder in found:
        left = deadline - time.monotonic()
        if left <= 0:
            skipped += 1
            continue
        size = walk_size(folder, Limits(max_entries, min(left, max_seconds)))
        if not size.root_readable:  # size unknown: listed, never dropped as "small"
            unreadable.append(folder)
            errors.append(f"leftover {size.first_error}")
        elif keep_leftover(size):
            sized.append(size)
    sized.sort(key=lambda r: -r.bytes)
    partial = bool(skipped or unreadable) or any(r.lower_bound for r in sized)
    return Leftovers(sized, sum(r.bytes for r in sized), partial, skipped, unreadable)


def _leftover_rows(sized: list[SizeResult]) -> list[dict[str, Any]]:
    return [
        {"folder": r.path, "size_gb": size_cell(r), "files": r.files, "notes": describe(r)}
        for r in sized[:TOP_LEFTOVERS_N]
    ]


def _profile_overview(
    ctx: Context,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], UserText]:
    """Biggest folders of the user profile at depth 1 and 2, from one bounded walk."""
    home = os.path.expanduser("~")
    prefix = len(home.rstrip("\\/")) + 1
    sizes: dict[tuple[str, ...], int] = defaultdict(int)

    def visit(path: str, st: os.stat_result) -> None:
        parts = path[prefix:].replace("/", "\\").split("\\")[:-1]  # folders only
        for depth in range(1, min(len(parts), PROFILE_DEPTH) + 1):
            sizes[tuple(parts[:depth])] += st.st_size

    result = walk_size(
        home, Limits(ctx.param(PROFILE_MAX_ENTRIES), ctx.param(PROFILE_BUDGET_S)), visit
    )

    def cell(n_bytes: int) -> float | Text:
        return (
            T("pcstate.common.at_least_gb", gb=gb(n_bytes)) if result.lower_bound else gb(n_bytes)
        )

    def rows(depth: int) -> list[dict[str, Any]]:
        chosen = sorted((k for k in sizes if len(k) == depth), key=lambda k: -sizes[k])
        return [
            {"folder": os.path.join(home, *k), "size_gb": cell(sizes[k])}
            for k in chosen[:TOP_FOLDERS_N]
        ]

    note = T(
        "pcstate.disk_usage.info.profile_scan",
        notes=describe(result) or T("pcstate.disk_usage.info.scan_complete"),
        size=cell(result.bytes),
    )
    return rows(1), rows(PROFILE_DEPTH), note


def run(ctx: Context) -> Outcome:
    errors: list[str] = []
    measured = _measure_categories(ctx, errors)
    metrics = category_metrics(measured)
    findings = category_findings(measured)
    info: dict[str, Any] = {
        "categories": [category_row(m) for m in sorted(measured, key=lambda m: -m.size.bytes)],
        "sizes": T("pcstate.disk_usage.info.sizes"),
        "workload": {
            "scan_max_entries": ctx.param(SCAN_MAX_ENTRIES),
            "scan_max_seconds": ctx.param(SCAN_MAX_SECONDS),
            "leftover_budget_s": ctx.param(LEFTOVER_BUDGET_S),
            "leftover_min_mb": LEFTOVER_MIN_MB,
            "profile_max_entries": ctx.param(PROFILE_MAX_ENTRIES),
            "profile_budget_s": ctx.param(PROFILE_BUDGET_S),
        },
    }
    if ctx.platform.os == "windows":
        ctx.progress(T("pcstate.disk_usage.progress.leftovers"))
        left = _leftovers(ctx, errors)
        info["possible_leftovers"] = _leftover_rows(left.sized)
        info["leftover_rule"] = RULE
        if left.not_measured:
            info["leftovers_not_measured"] = T(
                "pcstate.disk_usage.info.leftovers_not_measured", count=left.not_measured
            )
        if left.unreadable:
            info["leftovers_unreadable"] = [{"folder": f} for f in left.unreadable]
        metrics.append(
            Metric.of(
                "leftovers_gb",
                T("pcstate.disk_usage.metric.leftovers_gb"),
                "GB",
                Better.LOWER,
                gb(left.total_bytes),
                T("pcstate.disk_usage.note.leftovers_partial", min_mb=LEFTOVER_MIN_MB)
                if left.partial
                else T("pcstate.disk_usage.note.leftovers", min_mb=LEFTOVER_MIN_MB),
            )
        )
        findings += leftover_findings(left.sized, left.total_bytes, left.partial)
    ctx.progress(T("pcstate.disk_usage.progress.profile"))
    top1, top2, profile_note = _profile_overview(ctx)
    info["profile_folders"] = top1
    info["profile_subfolders"] = top2
    info["profile_scan"] = profile_note
    system_root = expand("%SystemDrive%\\") if ctx.platform.os == "windows" else "/"
    usage = psutil.disk_usage(system_root or "/")
    metrics.append(
        Metric.of(
            "system_free_gb",
            T("pcstate.disk_usage.metric.system_free_gb"),
            "GB",
            Better.HIGHER,
            gb(usage.free),
        )
    )
    findings += free_space_findings(usage.free / 1e9, usage.total / 1e9, metrics[0].value)
    findings += collection_finding("pcstate.disk_usage", errors, not ctx.platform.is_admin)
    return Outcome(metrics=metrics, info=info, findings=findings)
