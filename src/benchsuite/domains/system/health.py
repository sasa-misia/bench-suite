"""Objective health checks on the inventory. Pure function: inventory dict in, findings out.

Texts are catalog entries `system.finding.<name>.{message,evidence,recommendation,source}`.
"""

from __future__ import annotations

import os
from typing import Any

from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Finding, Severity
from benchsuite.core.proc import as_list
from benchsuite.domains.system.hardware import memory_type
from benchsuite.parameters.system import (
    BATTERY_HEALTH_WARN_PCT,
    DISK_TEMP_WARN_C,
    DISK_WEAR_WARN_PCT,
    SYSTEM_FREE_WARN_PCT,
    VBS_RUNNING,
)

AREA = "system"
# The Windows system drive letter (SystemDrive is "C:" on most machines, not all).
SYSTEM_DRIVE = os.environ.get("SYSTEMDRIVE", "C:").rstrip(":\\").upper()
PARTS = ("evidence", "recommendation", "source")


def finding(
    check: str, severity: Severity, parts: tuple[str, ...] = PARTS, **params: Any
) -> Finding:
    """A system finding whose texts are `system.finding.<name>.<part>` (message always)."""
    base = f"system.finding.{check}"

    def text(part: str) -> Text | str:
        return T(f"{base}.{part}", **params) if part in parts else ""

    return Finding(
        f"system.{check}",
        severity,
        AREA,
        T(f"{base}.message", **params),
        evidence=text("evidence"),
        recommendation=text("recommendation"),
        source=text("source"),
    )


def findings_for(info: dict[str, Any]) -> list[Finding]:
    win = info.get("windows")
    out: list[Finding] = []
    if win:
        out += _disks(win)
        out += _memory(win)
        out += _power(win)
        out += _security(win)
        out += _devices(win)
        out += _volumes(win)
        out += _partial(win, info.get("hardware") or {})
    return out


def _disks(win: dict[str, Any]) -> list[Finding]:
    out = []
    for d in as_list(win.get("disks")):
        name = d.get("model") or d.get("device_id")
        if d.get("health") not in (None, "Healthy"):
            out.append(
                finding(
                    "disk_health",
                    Severity.CRITICAL,
                    name=name,
                    health=d["health"],
                    operational=d.get("operational"),
                )
            )
        wear = d.get("wear_pct")
        if wear is not None and wear >= DISK_WEAR_WARN_PCT:
            out.append(
                finding(
                    "disk_wear",
                    Severity.WARNING,
                    ("recommendation", "source"),
                    name=name,
                    wear=wear,
                )
            )
        temp = d.get("temperature_c")
        if temp is not None and temp >= DISK_TEMP_WARN_C:
            out.append(
                finding(
                    "disk_temp",
                    Severity.WARNING,
                    ("recommendation", "source"),
                    name=name,
                    temp=temp,
                )
            )
        counters = [d.get("read_errors_total"), d.get("write_errors_total")]
        # Unreadable counters (non-admin) are reported by system.inventory_partial, not as 0.
        errors = sum(c for c in counters if c is not None)
        if errors > 0:
            out.append(
                finding("disk_errors", Severity.WARNING, ("source",), name=name, errors=errors)
            )
    return out


def _memory(win: dict[str, Any]) -> list[Finding]:
    out = []
    mem = win.get("memory") or {}
    modules = as_list(mem.get("modules"))
    if len(modules) == 1:
        out.append(
            finding(
                "ram_single_module",
                Severity.INFO,
                gb=modules[0].get("capacity_gb"),
                part=modules[0].get("part_number") or "?",
            )
        )
    slow = [
        m
        for m in modules
        if m.get("speed_mts") and m.get("configured_mts") and m["configured_mts"] < m["speed_mts"]
    ]
    if slow:
        m = slow[0]
        soldered = str(memory_type(m.get("smbios_memory_type")) or "").startswith("LP")
        out.append(
            finding(
                "ram_below_rated_soldered" if soldered else "ram_below_rated",
                Severity.INFO,
                ("recommendation", "source"),
                configured=m["configured_mts"],
                rated=m["speed_mts"],
            )
        )
    if mem.get("pagefile_mb") == 0:
        out.append(finding("no_pagefile", Severity.WARNING, ("recommendation", "source")))
    return out


def _power(win: dict[str, Any]) -> list[Finding]:
    out = []
    power = win.get("power") or {}
    plan = (power.get("plan") or {}).get("name")
    if plan:
        minimum = power.get("cpu_min_state_ac_pct")
        out.append(
            finding(
                "power_plan",
                Severity.INFO,
                ("evidence", "recommendation"),
                plan=plan,
                min_state="?" if minimum is None else minimum,
            )
        )
    battery = power.get("battery") or {}
    full, design = battery.get("full_charge_mwh"), battery.get("design_capacity_mwh")
    if full and design:
        health = full / design * 100.0
        if health < BATTERY_HEALTH_WARN_PCT:
            out.append(
                finding(
                    "battery_health",
                    Severity.WARNING,
                    ("evidence", "source"),
                    health=health,
                    full=full,
                    design=design,
                )
            )
    return out


def _security(win: dict[str, Any]) -> list[Finding]:
    out = []
    sec = win.get("security") or {}
    if sec.get("vbs_status") == VBS_RUNNING:
        out.append(
            finding(
                "vbs_on",
                Severity.INFO,
                services=[str(s) for s in as_list(sec.get("vbs_services_running"))],
            )
        )
    realtime = [a["name"] for a in as_list(sec.get("antivirus")) if a.get("realtime_on")]
    if realtime:
        out.append(
            finding(
                "antivirus_realtime", Severity.INFO, ("recommendation", "source"), names=realtime
            )
        )
    return out


def _devices(win: dict[str, Any]) -> list[Finding]:
    problems = as_list(win.get("problem_devices"))
    if not problems:
        return []
    devices = [f"{p.get('name')} ({p.get('error_code')})" for p in problems[:8]]
    return [finding("problem_devices", Severity.WARNING, count=len(problems), devices=devices)]


def _volumes(win: dict[str, Any]) -> list[Finding]:
    out = []
    for v in as_list(win.get("volumes")):
        if v.get("letter") != SYSTEM_DRIVE or not v.get("size_gb"):
            continue
        free_pct = v["free_gb"] / v["size_gb"] * 100.0
        if free_pct < SYSTEM_FREE_WARN_PCT:
            out.append(
                finding(
                    "low_free_space",
                    Severity.WARNING,
                    ("recommendation",),
                    free_pct=free_pct,
                    free_gb=v["free_gb"],
                )
            )
    return out


def _partial(win: dict[str, Any], hw: dict[str, Any]) -> list[Finding]:
    errors = [*(as_list(win.get("collection_errors"))), *(as_list(hw.get("collection_errors")))]
    if not errors:
        return []
    return [
        finding(
            "inventory_partial",
            Severity.INFO,
            ("evidence", "recommendation"),
            count=len(errors),
            errors="; ".join(errors[:6]),
        )
    ]
