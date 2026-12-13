"""pcstate.events: hardware and software health signals from the Windows event logs, uptime,
pending reboot and the last Windows update. Read-only."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psutil

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import BenchUnsupported, Better, Metric, Outcome
from benchsuite.core.proc import as_list
from benchsuite.domains.pcstate.common import NATIVE, collection_finding
from benchsuite.domains.pcstate.events_logic import (
    by_device,
    by_service,
    capped_categories,
    crash_groups,
    group_by,
    hardware_findings,
    pending_reboot_flags,
    pending_reboot_reasons,
    software_findings,
    state_findings,
)
from benchsuite.parameters.pcstate import (
    DISK_ERROR_EVENTS,
    EVENT_DAYS,
    EVENT_MAX_PER_QUERY,
    EVENTS_TIMEOUT_S,
    SCM_FAILURE_IDS,
    TOP_CRASHING_APPS_N,
)

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # every reader returns early outside Windows

# (metric key, title, raw key) — one count metric per category that could be read.
COUNTS = (
    ("whea_errors", T("pcstate.events.metric.whea_errors"), "whea"),
    ("bsod_count", T("pcstate.events.metric.bsod_count"), "bugcheck"),
    ("disk_errors", T("pcstate.events.metric.disk_errors"), "disk"),
    ("unexpected_shutdowns", T("pcstate.events.metric.unexpected_shutdowns"), "kernel_power"),
    ("app_crashes", T("pcstate.events.metric.app_crashes"), "app_crash"),
    ("service_failures", T("pcstate.events.metric.service_failures"), "service_failures"),
)
_REBOOT_KEYS = {
    "cbs": r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
    "windows_update": r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
}
_SESSION_MANAGER = r"SYSTEM\CurrentControlSet\Control\Session Manager"


def read_pending_reboot(errors: list[str]) -> dict[str, bool]:
    """Presence of the pending-reboot markers (HKLM, readable without admin)."""
    flags: dict[str, bool] = {}
    if sys.platform != "win32":
        return flags
    for name, path in _REBOOT_KEYS.items():
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path))
            flags[name] = True
        except FileNotFoundError:
            flags[name] = False
        except OSError as exc:
            errors.append(f"pending_reboot {name}: {exc}")
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SESSION_MANAGER) as k:
            value = winreg.QueryValueEx(k, "PendingFileRenameOperations")[0]
            flags["file_rename"] = bool(value)
    except FileNotFoundError:
        flags["file_rename"] = False
    except OSError as exc:
        errors.append(f"pending_reboot PendingFileRenameOperations: {exc}")
    return flags


def _collect(ctx: Context, days: int) -> dict[str, Any]:
    # "provider=id,id;provider=id": plain text, no quoting issues on the command line.
    providers = ";".join(f"{k}={','.join(map(str, v))}" for k, v in DISK_ERROR_EVENTS.items())
    data: dict[str, Any] = proc.powershell_json(
        NATIVE / "pcstate_events.ps1",
        [
            "-Days",
            str(days),
            "-MaxEvents",
            str(EVENT_MAX_PER_QUERY),
            "-DiskProviders",
            providers,
            "-ScmIds",
            ",".join(map(str, SCM_FAILURE_IDS)),
        ],
        timeout_s=EVENTS_TIMEOUT_S,
        log_to=ctx.raw_dir / "pcstate_events.log",
    )
    return data


def run(ctx: Context) -> Outcome:
    if ctx.platform.os != "windows":
        raise BenchUnsupported(T("pcstate.events.unsupported"))
    days = ctx.param(EVENT_DAYS)
    ctx.progress(T("pcstate.events.progress.reading", days=days))
    data = _collect(ctx, days)
    errors = list(as_list(data.get("collection_errors")))
    capped = capped_categories(data)
    metrics = []
    for key, title, raw in COUNTS:
        events = data.get(raw)
        if events is None:
            continue  # not readable: listed in collection_errors, never 0
        note = (
            T("pcstate.events.note.window_capped", days=days, cap=EVENT_MAX_PER_QUERY)
            if raw in capped
            else T("pcstate.events.note.window", days=days)
        )
        metrics.append(Metric.of(key, title, "count", Better.LOWER, len(events), note))
    boot = datetime.fromtimestamp(psutil.boot_time(), tz=UTC)
    uptime_days = (datetime.now(tz=UTC) - boot) / timedelta(days=1)
    flags = pending_reboot_flags(read_pending_reboot(errors))
    reasons = pending_reboot_reasons(dict.fromkeys(flags, True))
    hotfix = data.get("last_hotfix") or {}
    age = (date.today() - date.fromisoformat(hotfix["date"])).days if hotfix.get("date") else None
    hotfix_label = f"{hotfix.get('id')} ({hotfix.get('date')})" if hotfix else None
    findings = hardware_findings(data, days) + software_findings(data, days)
    findings += state_findings(uptime_days, flags, age, hotfix_label or "")
    findings += collection_finding("pcstate.events", errors, not ctx.platform.is_admin)
    info: dict[str, Any] = {
        "window_days": days,
        "last_boot": boot.isoformat(timespec="minutes"),
        "days_since_boot": round(uptime_days, 1),
        "pending_reboot": [{"reason": r} for r in reasons]
        if reasons
        else T("pcstate.events.info.no_pending_reboot"),
        "last_windows_update": hotfix_label or T("pcstate.events.info.not_readable"),
        "crashing_apps": [
            {"app": g.key, "crashes": g.count, "last_seen": g.last, "modules": g.detail}
            for g in crash_groups(as_list(data.get("app_crash")))[:TOP_CRASHING_APPS_N]
        ],
        "failing_services": [
            {"service": g.key, "failures": g.count, "last_seen": g.last, "event_ids": g.detail}
            for g in group_by(as_list(data.get("service_failures")), by_service)
        ],
        "disk_error_events": [
            {"event": g.key, "count": g.count, "last_seen": g.last}
            for g in group_by(as_list(data.get("disk")), by_device)
        ],
        "workload": {"window_days": days, "max_events_per_query": EVENT_MAX_PER_QUERY},
    }
    partial = sorted(capped & {"app_crash", "service_failures", "disk"})
    if partial:
        info["partial_rankings"] = T(
            "pcstate.events.info.partial_rankings", categories=partial, cap=EVENT_MAX_PER_QUERY
        )
    return Outcome(metrics=metrics, info=info, findings=findings)
