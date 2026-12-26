"""Pure logic of pcstate.startup: startup entries from the raw collection, enabled state, boot
performance events and findings. No I/O: unit-tested on recorded and synthetic samples."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from benchsuite.core.i18n import T, UserText, platform_text
from benchsuite.core.model import Finding, Severity
from benchsuite.core.proc import as_list
from benchsuite.domains.pcstate.common import AREA, exe_from_command
from benchsuite.parameters.pcstate import (
    BOOT_ITEM_DELAY_WARN_MS,
    BOOT_RECENT_COUNT,
    BOOT_SLOW_S,
    STARTUP_APPROVED_DISABLED_BIT,
    STARTUP_MANY_ITEMS,
)

BOOT_EVENT = 100
# Startup folders as reported by pcstate_startup.ps1 (Environment.SpecialFolder names).
FOLDER_SOURCE = {
    "Startup": T("pcstate.startup.source.folder_user"),
    "CommonStartup": T("pcstate.startup.source.folder_all_users"),
}
TASK_STATE_DISABLED = "Disabled"


@dataclass(frozen=True)
class StartupItem:
    source: UserText  # where it is registered (registry key, folder, task, service, autostart)
    name: str
    command: str
    exe: str | None
    enabled: bool | None  # None = state not readable
    exists: bool | None = None  # None = not checked (relative command, PATH lookup failed)
    publisher: str | None = None


def approved_enabled(first_byte: int | None) -> bool:
    """Task Manager's StartupApproved state: no value = never toggled = enabled; otherwise the
    first byte is even when enabled (assumption documented in parameters/pcstate.py)."""
    if first_byte is None:
        return True
    return not first_byte & STARTUP_APPROVED_DISABLED_BIT


def task_enabled(state: str | None) -> bool | None:
    """Scheduled task state: "Disabled" = off; a missing state is unknown (None), never
    assumed enabled; any other state (Ready, Running, Queued) = enabled."""
    if not state:
        return None
    return state != TASK_STATE_DISABLED


def windows_items(raw: Mapping[str, Any]) -> list[StartupItem]:
    """Registry Run/RunOnce, Startup folders and logon/boot tasks from pcstate_startup.ps1."""
    out = []
    for r in as_list(raw.get("run")):
        out.append(
            StartupItem(
                r["location"],
                r["name"],
                r.get("command") or "",
                exe_from_command(r.get("command") or ""),
                approved_enabled(r.get("approved_byte")),
            )
        )
    for f in as_list(raw.get("folders")):
        target = f.get("target") or ""
        command = f"{target} {f.get('arguments') or ''}".strip()
        out.append(
            StartupItem(
                FOLDER_SOURCE.get(f["location"], f["location"]),
                f["name"],
                command,
                target or None,
                approved_enabled(f.get("approved_byte")),
            )
        )
    for t in as_list(raw.get("tasks")):
        execute = t.get("execute") or ""
        out.append(
            StartupItem(
                T("pcstate.startup.source.task", triggers="/".join(t.get("triggers") or [])),
                t["path"],
                f"{execute} {t.get('arguments') or ''}".strip(),
                exe_from_command(execute) if execute else None,
                task_enabled(t.get("state")),
            )
        )
    return out


def _ms(data: Mapping[str, Any], key: str) -> float | None:
    value = data.get(key)
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class BootSummary:
    boots_s: tuple[float, ...]  # recent boot durations (event 100 BootTime), newest first
    main_path_s: float | None  # of the last boot
    post_boot_s: float | None
    last_time: str | None
    slow_items: tuple[dict[str, Any], ...]  # events 101-110 above the delay threshold


def boot_summary(events: Sequence[Mapping[str, Any]]) -> BootSummary:
    boots = [e for e in events if e.get("id") == BOOT_EVENT and _ms(e["data"], "BootTime")]
    boots.sort(key=lambda e: e["time"], reverse=True)
    recent = boots[:BOOT_RECENT_COUNT]
    worst: dict[str, dict[str, Any]] = {}
    for e in events:
        if e.get("id") == BOOT_EVENT:
            continue
        delay = _ms(e["data"], "DegradationTime")
        if delay is None or delay < BOOT_ITEM_DELAY_WARN_MS:
            continue
        name = e["data"].get("FriendlyName") or e["data"].get("Name") or "?"
        prev = worst.get(name)
        if prev is None or delay > prev["delay_ms"]:
            worst[name] = {
                "item": name,
                "file": e["data"].get("Name"),
                "event": e["id"],
                "delay_ms": delay,
                "date": e["time"][:10],
                "times": (prev["times"] + 1) if prev else 1,
            }
        else:
            prev["times"] += 1
    last = recent[0]["data"] if recent else {}
    main = _ms(last, "MainPathBootTime")
    post = _ms(last, "BootPostBootTime")
    return BootSummary(
        tuple((_ms(e["data"], "BootTime") or 0.0) / 1e3 for e in recent),
        main / 1e3 if main is not None else None,
        post / 1e3 if post is not None else None,
        recent[0]["time"] if recent else None,
        tuple(sorted(worst.values(), key=lambda r: -r["delay_ms"])),
    )


def _seconds(value: float | None) -> float | UserText:
    return T("pcstate.common.not_available") if value is None else round(value, 1)


def findings(
    items: Sequence[StartupItem],
    third_party_enabled: Sequence[StartupItem],
    boot: BootSummary | None,
    os_name: str,
) -> list[Finding]:
    """`items`: every entry found; `third_party_enabled`: the enabled third-party ones."""
    out = []
    where = platform_text("pcstate.startup.advice.where_to_disable", os_name)
    if len(third_party_enabled) > STARTUP_MANY_ITEMS:
        out.append(
            Finding(
                "pcstate.many_startup_items",
                Severity.WARNING,
                AREA,
                T("pcstate.startup.finding.many_items.message", count=len(third_party_enabled)),
                evidence=", ".join(i.name for i in third_party_enabled),
                recommendation=where,
                source=T("pcstate.startup.finding.many_items.source", threshold=STARTUP_MANY_ITEMS),
            )
        )
    broken = [i for i in items if i.exists is False]
    if broken:
        out.append(
            Finding(
                "pcstate.broken_startup_items",
                Severity.WARNING,
                AREA,
                T("pcstate.startup.finding.broken_items.message", count=len(broken)),
                evidence="; ".join(f"{i.name} → {i.exe}" for i in broken[:10]),
                recommendation=platform_text(
                    "pcstate.startup.finding.broken_items.recommendation", os_name
                ),
                source=T("pcstate.startup.finding.broken_items.source"),
            )
        )
    if boot and boot.boots_s and boot.boots_s[0] > BOOT_SLOW_S:
        out.append(
            Finding(
                "pcstate.slow_boot",
                Severity.WARNING,
                AREA,
                T("pcstate.startup.finding.slow_boot.message", seconds=boot.boots_s[0]),
                evidence=T(
                    "pcstate.startup.finding.slow_boot.evidence",
                    main=_seconds(boot.main_path_s),
                    post=_seconds(boot.post_boot_s),
                    boots=len(boot.boots_s),
                    median=statistics.median(boot.boots_s),
                ),
                recommendation=where,
                source=T("pcstate.startup.finding.slow_boot.source", threshold=BOOT_SLOW_S),
            )
        )
    if boot and boot.slow_items:
        out.append(
            Finding(
                "pcstate.boot_slowed_by",
                Severity.WARNING,
                AREA,
                T("pcstate.startup.finding.boot_slowed_by.message", count=len(boot.slow_items)),
                evidence="; ".join(
                    f"{r['item']} +{r['delay_ms'] / 1e3:.1f} s (×{r['times']})"
                    for r in boot.slow_items[:8]
                ),
                recommendation=T("pcstate.startup.finding.boot_slowed_by.recommendation"),
                source=T(
                    "pcstate.startup.finding.boot_slowed_by.source",
                    threshold=BOOT_ITEM_DELAY_WARN_MS,
                ),
            )
        )
    return out
