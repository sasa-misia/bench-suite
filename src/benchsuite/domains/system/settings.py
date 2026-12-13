"""Windows settings that matter to real-time work: power saving, duplicate radios, services of
another CPU maker, and registry "optimisations" that do nothing or do harm. Reads only.

A setting is reported for what is documented about it, never as the proven cause of a problem:
only the audio and latency tests measure an effect.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import Finding, Outcome, Severity
from benchsuite.core.paths import repo_root
from benchsuite.core.proc import as_list
from benchsuite.domains.system.health import finding
from benchsuite.parameters.system import (
    BOOT_START,
    MMCSS_MIN_RESPONSIVENESS,
    MMCSS_OFF,
    NETWORK_THROTTLING_OFF,
    PRIORITY_SAME_AS_DEFAULT,
    SETTINGS_TIMEOUT_S,
    VENDOR_SERVICES,
    WINDOWS_CLIENT,
    WINDOWS_DEFAULTS,
)

FULL = 100
Row = dict[str, Any]


def _value(name: str, value: int) -> UserText:
    if name in ("usb_suspend", "cpu_idle_disabled"):
        return T("common.yes" if value else "common.no")
    if name == "pcie_saving":
        return T("system.settings.saving", level=value)
    return f"{value}%" if name.endswith("_pct") else str(value)


def _changes(raw: Mapping[str, Any]) -> list[tuple[str, int, Text, bool]]:
    """Values changed from the Windows default: (setting, value, what it really does, harmful)."""
    out: list[tuple[str, int, Text, bool]] = []
    media = raw.get("multimedia") or {}
    reserve = media.get("system_responsiveness")
    if reserve == MMCSS_OFF:
        out.append(("system_responsiveness", reserve, T("system.settings.mmcss_off"), True))
    elif reserve is not None and not (MMCSS_MIN_RESPONSIVENESS <= reserve < MMCSS_OFF):
        out.append(("system_responsiveness", reserve, T("system.settings.mmcss_clamped"), False))
    if media.get("network_throttling") in NETWORK_THROTTLING_OFF:
        text = T("system.settings.throttling_off")
        out.append(("network_throttling", media["network_throttling"], text, False))
    priority = raw.get("priority_separation")
    if raw.get("product_type") == WINDOWS_CLIENT and priority in PRIORITY_SAME_AS_DEFAULT:
        out.append(("priority_separation", priority, T("system.settings.priority_same"), False))
    for driver in as_list(raw.get("power_drivers")):
        if driver["start"] != BOOT_START:
            text = T("system.settings.power_driver")
            out.append((driver["name"], driver["start"], text, True))
    if (raw.get("power") or {}).get("cpu_idle_disabled"):
        out.append(("cpu_idle_disabled", 1, T("system.settings.idle_disabled"), True))
    return out


def saving(power: Mapping[str, Any]) -> list[str]:
    """Power-saving settings active on mains power."""
    below = ((n, power.get(n)) for n in ("cpu_min_pct", "unparked_cores_pct"))
    low = [n for n, value in below if value is not None and value < FULL]  # 0 is a value
    return low + [n for n in ("usb_suspend", "pcie_saving") if power.get(n)]


def other_vendor_services(raw: Mapping[str, Any]) -> list[str]:
    """Running platform services of a CPU maker whose CPU (and GPU) is not in this PC."""
    present = " ".join(str(v) for v in [raw.get("cpu_vendor"), *as_list(raw.get("gpu_vendors"))])
    if not raw.get("cpu_vendor"):
        return []
    running = {s["name"].lower(): s.get("title") or s["name"] for s in _services(raw)}
    return [
        f"{running[name.lower()]} ({name})"
        for vendor, names in VENDOR_SERVICES.items()
        if vendor.lower() not in present.lower()
        for name in names
        if name.lower() in running
    ]


def _services(raw: Mapping[str, Any]) -> list[dict[str, Any]]:
    return as_list(raw.get("running_services"))


def rows(raw: Mapping[str, Any]) -> list[Row]:
    notes = {name: text for name, _, text, _ in _changes(raw)}
    power, media = raw.get("power") or {}, raw.get("multimedia") or {}
    values = {**power, **media, "priority_separation": raw.get("priority_separation")}
    values |= {d["name"]: d["start"] for d in as_list(raw.get("power_drivers"))}
    return [
        {
            "setting": T(f"system.setting.{name}"),
            "current": _value(name, value),
            "windows_default": WINDOWS_DEFAULTS.get(name),
            "notes": notes.get(name),
        }
        for name, value in values.items()
        if value is not None
    ]


def findings(raw: Mapping[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    active = saving(raw.get("power") or {})
    if active:
        items = [T(f"system.setting.{n}") for n in active]
        out.append(finding("power_saving_ac", Severity.INFO, items=items))
    for check, field in (("two_wifi", "wifi_connected"), ("two_bluetooth", "bluetooth_radios")):
        names = as_list(raw.get(field))
        if len(names) > 1:
            out.append(finding(check, Severity.WARNING, count=len(names), names=names))
    services = other_vendor_services(raw)
    if services:
        out.append(
            finding("other_vendor_services", Severity.INFO, count=len(services), names=services[:8])
        )
    for check, harmful, severity in (
        ("tuning_harmful", True, Severity.WARNING),
        ("tuning_no_benefit", False, Severity.INFO),
    ):
        items = [
            T("system.settings.change", name=T(f"system.setting.{n}"), value=v, effect=text)
            for n, v, text, is_harmful in _changes(raw)
            if is_harmful == harmful
        ]
        if items:
            out.append(finding(check, severity, count=len(items), items=items))
    errors = as_list(raw.get("collection_errors"))
    if errors:
        text = "; ".join(str(e) for e in errors[:6])
        parts = ("evidence", "recommendation")
        out.append(
            finding("settings_partial", Severity.INFO, parts, count=len(errors), errors=text)
        )
    return out


def run(ctx: Context) -> Outcome:
    raw = proc.powershell_json(
        repo_root() / "native" / "windows" / "system_settings.ps1",
        timeout_s=SETTINGS_TIMEOUT_S,
        log_to=ctx.raw_dir / "settings.log",
    )
    return Outcome(info={"settings_read": rows(raw)}, findings=findings(raw))
