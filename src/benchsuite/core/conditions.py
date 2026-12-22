"""Measurement conditions: wait for a quiet machine, then record the state each result ran in.

Results are only comparable when they ran in comparable conditions; the report shows these
values next to every result and flags the ones that make a number less trustworthy.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

import psutil

from benchsuite.core import power_mode
from benchsuite.parameters.core import QUIET_CPU_PCT, QUIET_SAMPLE_S
from benchsuite.parameters.stats import BUSY_NOT_COMPARED_PCT


def wait_quiet(max_wait_s: float) -> tuple[float, float]:
    """Wait until system CPU usage drops below QUIET_CPU_PCT or max_wait_s passes.

    Returns (last measured CPU %, seconds waited).
    """
    start = time.monotonic()
    usage = psutil.cpu_percent(interval=QUIET_SAMPLE_S)
    while usage > QUIET_CPU_PCT and time.monotonic() - start < max_wait_s:
        usage = psutil.cpu_percent(interval=QUIET_SAMPLE_S)
    return usage, time.monotonic() - start


def was_in_standby(conditions: Mapping[str, Any]) -> bool:
    """The PC was in standby during the test: its numbers do not describe the PC."""
    return bool(conditions.get("standby_s"))


def was_too_busy(conditions: Mapping[str, Any]) -> bool:
    """Other programs used so much CPU that the numbers describe them too."""
    usage = conditions.get("background_cpu_pct")
    return isinstance(usage, int | float) and usage > BUSY_NOT_COMPARED_PCT


def standby_unknown(conditions: Mapping[str, Any]) -> bool:
    """The test looked for a standby and could not tell. Runs older than 0.2.1 did not look."""
    return "standby_s" in conditions and conditions["standby_s"] is None


def on_battery() -> bool | None:
    """None: no battery, or a system that does not say whether the power supply is connected
    (Linux with a charge limit): "does not say" must not become "on battery"."""
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if battery is None or battery.power_plugged is None:
        return None
    return not battery.power_plugged


def snapshot(background_cpu_pct: float, waited_s: float) -> dict[str, Any]:
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    freq = psutil.cpu_freq()
    memory = psutil.virtual_memory()
    return {
        "background_cpu_pct": round(background_cpu_pct, 1),
        "waited_for_quiet_s": round(waited_s, 1),
        "quiet": background_cpu_pct <= QUIET_CPU_PCT,
        "on_battery": on_battery(),
        "battery_pct": round(battery.percent, 0) if battery is not None else None,
        "cpu_freq_mhz": round(freq.current) if freq is not None else None,
        "power_mode": power_mode.current(),
        "ram_available_gb": round(memory.available / 1e9, 2),
    }
