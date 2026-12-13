"""Hardware report: turns the raw inventories into readable tables (one per component class)."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from typing import Any

from benchsuite.core.proc import as_list
from benchsuite.parameters.system import (
    LINUX_CPU_FLAGS,
    SMBIOS_MEMORY_TYPES,
    WIFI_PRIVATE_KEYS,
    WINDOWS_CPU_FEATURES,
)

Row = dict[str, Any]


def cpu_features() -> list[str] | None:
    """Instruction-set extensions the OS reports; None when this OS cannot tell."""
    if sys.platform == "win32":
        present = ctypes.windll.kernel32.IsProcessorFeaturePresent
        return [name for name, pf in WINDOWS_CPU_FEATURES.items() if present(pf)]
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        text = cpuinfo.read_text(encoding="utf-8", errors="replace")
        flags = set()
        for line in text.splitlines():
            if line.lower().startswith(("flags", "features")):
                flags |= set(line.split(":", 1)[1].split())
        return [name for name, flag in LINUX_CPU_FLAGS.items() if flag in flags]
    return None


def _gb(value: float | None, digits: int = 1) -> float | None:
    return round(value, digits) if value is not None else None


def memory_type(code: int | None) -> str | None:
    if code is None:
        return None
    return SMBIOS_MEMORY_TYPES.get(code, f"SMBIOS {code}")


def battery_health_pct(battery: dict[str, Any]) -> float | None:
    full, design = battery.get("full_charge_mwh"), battery.get("design_capacity_mwh")
    return round(full / design * 100.0, 1) if full and design else None


def public_wifi(wifi: dict[str, Any] | None) -> dict[str, Any] | None:
    """Wi-Fi link facts without the fields that identify the network or the device."""
    if not wifi:
        return None
    return {k: v for k, v in wifi.items() if not any(p in k.lower() for p in WIFI_PRIVATE_KEYS)}


def tables(
    win: dict[str, Any], hw: dict[str, Any], features: list[str] | None
) -> dict[str, list[Row]]:
    """Component tables for the report (`info` lists of flat dicts). Pure function."""
    cpu = win.get("cpu") or {}
    cpu_hw = hw.get("cpu") or {}
    mem = win.get("memory") or {}
    slots = hw.get("memory_slots") or {}
    out: dict[str, list[Row]] = {}
    out["cpu"] = [
        {
            "model": cpu.get("name"),
            "cores": cpu.get("cores"),
            "threads": cpu.get("threads"),
            "base_mhz": cpu.get("base_mhz"),
            "l2_kb": cpu.get("l2_kb"),
            "l3_kb": cpu.get("l3_kb"),
            "socket": cpu_hw.get("socket"),
            "id": cpu_hw.get("caption"),
            "instructions": features,
        }
    ]
    out["memory_modules"] = [
        {
            "slot": m.get("slot"),
            "size_gb": m.get("capacity_gb"),
            "type": memory_type(m.get("smbios_memory_type")),
            "rated_mts": m.get("speed_mts"),
            "configured_mts": m.get("configured_mts"),
            "manufacturer": m.get("manufacturer"),
            "part_number": m.get("part_number"),
            "slots_total": slots.get("slots_total"),
            "board_max_gb": slots.get("max_capacity_gb"),
        }
        for m in as_list(mem.get("modules"))
    ]
    vram = {g.get("name"): g for g in as_list(hw.get("gpu_adapters"))}
    out["gpus"] = [
        {
            "model": g.get("name"),
            "vram_mb": (vram.get(g.get("name")) or {}).get("vram_mb"),
            "driver": g.get("driver_version"),
            "driver_date": g.get("driver_date"),
            "mode": g.get("mode"),
        }
        for g in as_list(win.get("gpus"))
    ]
    out["monitors"] = [
        {
            "manufacturer": m.get("manufacturer"),
            "model": m.get("model"),
            "year": m.get("year"),
            "size_cm": m.get("size_cm"),
        }
        for m in as_list(hw.get("monitors"))
    ]
    out["disks"] = [
        {
            "model": d.get("model"),
            "bus": d.get("bus_type"),
            "type": d.get("media_type"),
            "size_gb": d.get("size_gb"),
            "health": d.get("health"),
            "temp_c": d.get("temperature_c"),
            "wear_pct": d.get("wear_pct"),
            "power_on_hours": d.get("power_on_hours"),
            "firmware": d.get("firmware"),
        }
        for d in as_list(win.get("disks"))
    ]
    out["volumes"] = [
        {
            "drive": v.get("letter"),
            "label": v.get("label"),
            "fs": v.get("fs"),
            "size_gb": v.get("size_gb"),
            "free_gb": v.get("free_gb"),
            "type": v.get("drive_type"),
        }
        for v in as_list(win.get("volumes"))
    ]
    out["network_adapters"] = [
        {
            "name": a.get("name"),
            "adapter": a.get("description"),
            "status": a.get("status"),
            "link_speed": a.get("link_speed"),
            "media": a.get("media"),
            "driver": a.get("driver"),
        }
        for a in as_list(hw.get("network_adapters"))
    ]
    wifi = public_wifi(hw.get("wifi"))
    if wifi:
        out["wifi"] = [wifi]
    out["audio_devices"] = [
        {"name": a.get("name"), "manufacturer": a.get("manufacturer"), "status": a.get("status")}
        for a in as_list(win.get("audio_devices"))
    ]
    out["usb_devices"] = [
        {"device": u.get("name"), "status": u.get("status")} for u in as_list(hw.get("usb_devices"))
    ]
    out["bluetooth_devices"] = [
        {"device": b.get("name"), "status": b.get("status")}
        for b in as_list(hw.get("bluetooth_devices"))
    ]
    battery = (win.get("power") or {}).get("battery") or {}
    if battery:
        out["battery"] = [
            {
                "charge_pct": battery.get("charge_pct"),
                "design_capacity_mwh": battery.get("design_capacity_mwh"),
                "full_charge_mwh": battery.get("full_charge_mwh"),
                "health_pct": battery_health_pct(battery),
                "cycles": hw.get("battery_cycle_count"),
            }
        ]
    sec = win.get("security") or {}
    tpm = hw.get("tpm") or {}
    computer = win.get("computer") or {}
    out["board_security"] = [
        {
            "computer": " ".join(
                x for x in (computer.get("manufacturer"), computer.get("model")) if x
            )
            or None,
            "motherboard": computer.get("board"),
            "bios": computer.get("bios"),
            "firmware": hw.get("firmware_type"),
            "secure_boot": hw.get("secure_boot"),
            "tpm": tpm.get("spec_version") if tpm.get("present") else (False if tpm else None),
            "vbs": sec.get("vbs_status"),
        }
    ]
    return {name: rows for name, rows in out.items() if rows}
