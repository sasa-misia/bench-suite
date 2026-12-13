"""Pure logic of pcstate.events: event grouping, pending-reboot reading and findings.
No I/O: unit-tested on recorded and synthetic event lists."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import Finding, Severity
from benchsuite.core.proc import as_list
from benchsuite.domains.pcstate.common import AREA, joined
from benchsuite.parameters.pcstate import (
    APP_CRASH_MODULE_PROP,
    APP_CRASH_WARN_COUNT,
    DISK_DATA_AT_RISK,
    EVENT_MAX_PER_QUERY,
    KERNEL_POWER_WARN_COUNT,
    SCM_SERVICE_PROP,
    TOP_CRASHING_APPS_N,
    UPDATE_STALE_DAYS,
    UPTIME_WARN_DAYS,
)

# Windows event levels (System.Diagnostics.Eventing.Reader.StandardEventLevel).
LEVEL_CRITICAL, LEVEL_ERROR = 1, 2


@dataclass(frozen=True)
class Group:
    key: str
    count: int
    last: str  # ISO date of the newest event
    detail: str  # event ids, or faulting modules for app crashes (data, no words)


Event = Mapping[str, Any]


def capped_categories(data: Mapping[str, Any]) -> set[str]:
    """Raw categories whose query returned EVENT_MAX_PER_QUERY events: truncated, so counts are
    minimums and rankings partial. The script lists them in `capped` (labels "disk <provider>"
    belong to "disk"); a list that reached the cap counts as truncated too (older outputs)."""
    out = {str(label).split(" ")[0] for label in as_list(data.get("capped"))}
    for key, events in data.items():
        listed = isinstance(events, list) and key not in ("capped", "collection_errors")
        if listed and len(events) >= EVENT_MAX_PER_QUERY:
            out.add(key)
    return out


def count_text(n: int, capped: bool) -> int | Text:
    """A count, or "at least N" when the query was truncated."""
    return T("pcstate.events.at_least", count=n) if capped else n


def _source(days: int, detail: Text, capped: bool) -> Text:
    if capped:
        return T("pcstate.events.source_capped", days=days, detail=detail, cap=EVENT_MAX_PER_QUERY)
    return T("pcstate.events.source", days=days, detail=detail)


def by_provider_id(e: Event) -> str:
    return f"{e.get('provider')} {e.get('id')}"


def by_device(e: Event) -> str:
    r"""Storage events name the device first (e.g. \Device\Harddisk1\DR1): a USB stick or
    card reader is not the system SSD."""
    props = as_list(e.get("props"))
    return by_provider_id(e) + (f" ({props[0]})" if props else "")


def by_app(e: Event) -> str:
    props = as_list(e.get("props"))
    return str(props[0]) if props else "?"


def by_service(e: Event) -> str:
    """Service name of an SCM event (its position depends on the event id)."""
    props = as_list(e.get("props"))
    index = SCM_SERVICE_PROP.get(int(e.get("id") or 0), 0)
    return str(props[index]) if len(props) > index else "?"


def group_by(events: Sequence[Event], key: Callable[[Event], str]) -> list[Group]:
    """Events grouped by `key` (app, service, provider/id); most frequent first."""
    groups: dict[str, list[Event]] = {}
    for e in events:
        groups.setdefault(key(e), []).append(e)
    out = []
    for name, items in groups.items():
        newest = max(items, key=lambda e: str(e.get("time")))
        ids = sorted({int(e.get("id") or 0) for e in items})
        out.append(Group(name, len(items), str(newest.get("time"))[:10], ", ".join(map(str, ids))))
    return sorted(out, key=lambda g: (-g.count, g.key))


def crash_groups(events: Sequence[Event]) -> list[Group]:
    """Application Error 1000: props[0] = app, props[APP_CRASH_MODULE_PROP] = faulting module."""
    groups = group_by(events, by_app)
    modules: dict[str, set[str]] = {}
    for e in events:
        props = as_list(e.get("props"))
        if len(props) > APP_CRASH_MODULE_PROP:
            modules.setdefault(str(props[0]), set()).add(str(props[APP_CRASH_MODULE_PROP]))
    return [
        Group(g.key, g.count, g.last, ", ".join(sorted(modules.get(g.key, set())))) for g in groups
    ]


REBOOT_REASONS = {
    "cbs": T("pcstate.events.reboot_reason.cbs"),
    "windows_update": T("pcstate.events.reboot_reason.windows_update"),
    "file_rename": T("pcstate.events.reboot_reason.file_rename"),
}


def pending_reboot_flags(flags: Mapping[str, bool]) -> list[str]:
    """Ids of the pending-reboot markers that are set (keys of REBOOT_REASONS)."""
    return [k for k, on in flags.items() if on and k in REBOOT_REASONS]


def pending_reboot_reasons(flags: Mapping[str, bool]) -> list[Text]:
    return [REBOOT_REASONS[k] for k in pending_reboot_flags(flags)]


def _f(fid: str, sev: Severity, msg: Text, evidence: UserText, rec: Text, source: Text) -> Finding:
    return Finding(f"pcstate.{fid}", sev, AREA, msg, evidence, rec, source)


def _counted(groups: Sequence[Group]) -> str:
    """Evidence list of groups: "<key>: <count>× (<last date>)" (data and symbols only)."""
    return "; ".join(f"{g.key}: {g.count}× ({g.last})" for g in groups)


def hardware_findings(data: Mapping[str, Any], days: int) -> list[Finding]:
    capped = capped_categories(data)
    out = []
    whea = as_list(data.get("whea"))
    if whea:
        severe = [e for e in whea if e.get("level") in (LEVEL_CRITICAL, LEVEL_ERROR)]
        cut = "whea" in capped
        out.append(
            _f(
                "whea_errors",
                Severity.CRITICAL if severe else Severity.WARNING,
                T(
                    "pcstate.events.finding.whea_errors.message",
                    count=count_text(len(whea), cut),
                    uncorrected=count_text(len(severe), cut),
                ),
                _counted(group_by(whea, by_provider_id)[:5]),
                T("pcstate.events.finding.whea_errors.recommendation"),
                _source(days, T("pcstate.events.finding.whea_errors.source"), cut),
            )
        )
    bugchecks = as_list(data.get("bugcheck"))
    if bugchecks:
        cut = "bugcheck" in capped
        out.append(
            _f(
                "bsod",
                Severity.CRITICAL,
                T(
                    "pcstate.events.finding.bsod.message",
                    count=count_text(len(bugchecks), cut),
                    days=days,
                ),
                "; ".join(
                    f"{e.get('time', '')[:10]}: {(e.get('props') or ['?'])[0]}"
                    for e in bugchecks[:5]
                ),
                T("pcstate.events.finding.bsod.recommendation"),
                _source(days, T("pcstate.events.finding.bsod.source"), cut),
            )
        )
    disk = as_list(data.get("disk"))
    if disk:
        risk = any((e.get("provider"), e.get("id")) in DISK_DATA_AT_RISK for e in disk)
        cut = "disk" in capped
        out.append(
            _f(
                "disk_errors",
                Severity.CRITICAL if risk else Severity.WARNING,
                T("pcstate.events.finding.disk_errors.message", count=count_text(len(disk), cut)),
                _counted(group_by(disk, by_device)[:6]),
                T("pcstate.events.finding.disk_errors.recommendation"),
                _source(days, T("pcstate.events.finding.disk_errors.source"), cut),
            )
        )
    power = as_list(data.get("kernel_power"))
    if power:
        cut = "kernel_power" in capped
        out.append(
            _f(
                "unexpected_shutdowns",
                Severity.WARNING if len(power) >= KERNEL_POWER_WARN_COUNT else Severity.INFO,
                T(
                    "pcstate.events.finding.unexpected_shutdowns.message",
                    count=count_text(len(power), cut),
                ),
                ", ".join(str(e.get("time", ""))[:16] for e in power[:6]),
                T("pcstate.events.finding.unexpected_shutdowns.recommendation"),
                _source(
                    days,
                    T(
                        "pcstate.events.finding.unexpected_shutdowns.source",
                        threshold=KERNEL_POWER_WARN_COUNT,
                    ),
                    cut,
                ),
            )
        )
    return out


def software_findings(data: Mapping[str, Any], days: int) -> list[Finding]:
    capped = capped_categories(data)
    out = []
    crashes = [
        g for g in crash_groups(as_list(data.get("app_crash"))) if g.count >= APP_CRASH_WARN_COUNT
    ]
    if crashes:
        cut = "app_crash" in capped
        out.append(
            _f(
                "app_crashes",
                Severity.WARNING,
                T(
                    "pcstate.events.finding.app_crashes.message_partial"
                    if cut
                    else "pcstate.events.finding.app_crashes.message",
                    count=len(crashes),
                ),
                "; ".join(
                    f"{g.key}: {g.count}× ({g.detail})" for g in crashes[:TOP_CRASHING_APPS_N]
                ),
                T("pcstate.events.finding.app_crashes.recommendation"),
                _source(
                    days,
                    T(
                        "pcstate.events.finding.app_crashes.source",
                        threshold=APP_CRASH_WARN_COUNT,
                    ),
                    cut,
                ),
            )
        )
    services = group_by(as_list(data.get("service_failures")), by_service)
    if services:
        cut = "service_failures" in capped
        out.append(
            _f(
                "service_failures",
                Severity.INFO,
                T(
                    "pcstate.events.finding.service_failures.message_partial"
                    if cut
                    else "pcstate.events.finding.service_failures.message",
                    count=len(services),
                ),
                "; ".join(f"{g.key}: {g.count}× ({g.detail}; {g.last})" for g in services[:8]),
                T("pcstate.events.finding.service_failures.recommendation"),
                _source(days, T("pcstate.events.finding.service_failures.source"), cut),
            )
        )
    return out


def state_findings(
    uptime_days: float, reboot_flags: Sequence[str], hotfix_age_days: int | None, hotfix: str
) -> list[Finding]:
    """`reboot_flags`: ids from pending_reboot_flags()."""
    out = []
    if reboot_flags:
        only_rename = all(f == "file_rename" for f in reboot_flags)
        out.append(
            _f(
                "pending_reboot",
                Severity.INFO if only_rename else Severity.WARNING,
                T("pcstate.events.finding.pending_reboot.message"),
                joined([REBOOT_REASONS[f] for f in reboot_flags]),
                T("pcstate.events.finding.pending_reboot.recommendation"),
                T("pcstate.events.finding.pending_reboot.source"),
            )
        )
    if uptime_days > UPTIME_WARN_DAYS:
        out.append(
            _f(
                "long_uptime",
                Severity.INFO,
                T("pcstate.events.finding.long_uptime.message", days=uptime_days),
                T("pcstate.events.finding.long_uptime.evidence", threshold=UPTIME_WARN_DAYS),
                T("pcstate.events.finding.long_uptime.recommendation"),
                T("pcstate.events.finding.long_uptime.source"),
            )
        )
    if hotfix_age_days is not None and hotfix_age_days > UPDATE_STALE_DAYS:
        out.append(
            _f(
                "stale_updates",
                Severity.WARNING,
                T("pcstate.events.finding.stale_updates.message", days=hotfix_age_days),
                hotfix,
                T("pcstate.events.finding.stale_updates.recommendation"),
                T("pcstate.events.finding.stale_updates.source", threshold=UPDATE_STALE_DAYS),
            )
        )
    return out
