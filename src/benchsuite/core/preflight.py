"""Pre-flight check: is the machine able to run benchmarks right now without choking?

Measures available RAM and CPU load, lists the biggest consumers and recommends what to close.
Benchmarks then also check their own needs (e.g. RAM for large arrays or models) and skip.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import psutil

from benchsuite.core.i18n import T, Text
from benchsuite.parameters.core import (
    PREFLIGHT_CPU_SAMPLE_S,
    PREFLIGHT_KNOWN_HOGS,
    PREFLIGHT_OS_PROCESSES,
    PREFLIGHT_RAM_CRITICAL_GB,
    PREFLIGHT_RAM_WARN_GB,
    PREFLIGHT_TOP_N,
    QUIET_CPU_PCT,
)

GB = 1e9


@dataclass(frozen=True)
class Consumer:
    name: str
    pid: int
    cpu_pct: float  # of the whole machine
    memory_gb: float  # private memory on Windows, RSS elsewhere


@dataclass(frozen=True)
class Preflight:
    ram_available_gb: float
    ram_total_gb: float
    cpu_pct: float
    level: str  # "ok" | "warning" | "critical"
    top_cpu: tuple[Consumer, ...]
    top_memory: tuple[Consumer, ...]
    advice: tuple[Text, ...] = field(default=())
    on_battery: bool | None = None  # None: no battery, or the system does not say

    def as_dict(self) -> dict[str, Any]:
        return {
            "ram_available_gb": round(self.ram_available_gb, 2),
            "ram_total_gb": round(self.ram_total_gb, 2),
            "cpu_pct": round(self.cpu_pct, 1),
            "level": self.level,
            "on_battery": self.on_battery,
            "top_cpu": [c.__dict__ for c in self.top_cpu],
            "top_memory": [c.__dict__ for c in self.top_memory],
        }


def _sample() -> tuple[float, list[Consumer]]:
    own = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    procs = [p for p in psutil.process_iter(["name"]) if p.pid not in own]
    for p in procs:
        try:
            p.cpu_percent(None)
        except (psutil.Error, OSError):
            continue  # vanished or protected: it simply is not listed
    total_cpu = psutil.cpu_percent(interval=PREFLIGHT_CPU_SAMPLE_S)
    cores = psutil.cpu_count() or 1
    out = []
    for p in procs:
        try:
            mem = p.memory_info()
            private = getattr(mem, "private", mem.rss)
            out.append(
                Consumer(p.info["name"] or "?", p.pid, p.cpu_percent(None) / cores, private / GB)
            )
        except (psutil.Error, OSError):
            continue
    return total_cpu, out


def classify(available_gb: float, cpu_pct: float, on_battery: bool | None = None) -> str:
    """On battery a laptop lowers its speed to save energy: numbers are lower, not comparable."""
    if available_gb < PREFLIGHT_RAM_CRITICAL_GB:
        return "critical"
    if available_gb < PREFLIGHT_RAM_WARN_GB or cpu_pct > QUIET_CPU_PCT or on_battery:
        return "warning"
    return "ok"


def advice_for(consumers: list[Consumer], level: str, on_battery: bool | None = None) -> list[Text]:
    if level == "ok":
        return []
    names = {c.name for c in consumers}
    kinds = ["battery"] if on_battery else []
    kinds += [kind for name, kind in PREFLIGHT_KNOWN_HOGS.items() if name in names]
    kinds.append("close_apps")
    return [T(f"preflight.advice.{kind}") for kind in dict.fromkeys(kinds)]


def check() -> Preflight:
    memory = psutil.virtual_memory()
    cpu, consumers = _sample()
    apps = [c for c in consumers if c.name not in PREFLIGHT_OS_PROCESSES]
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    on_battery = None if battery is None else not battery.power_plugged
    level = classify(memory.available / GB, cpu, on_battery)
    return Preflight(
        ram_available_gb=memory.available / GB,
        ram_total_gb=memory.total / GB,
        cpu_pct=cpu,
        level=level,
        top_cpu=tuple(sorted(apps, key=lambda c: -c.cpu_pct)[:PREFLIGHT_TOP_N]),
        top_memory=tuple(sorted(apps, key=lambda c: -c.memory_gb)[:PREFLIGHT_TOP_N]),
        advice=tuple(advice_for(apps, level, on_battery)),
        on_battery=on_battery,
    )
