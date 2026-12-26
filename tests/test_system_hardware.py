from __future__ import annotations

import pytest

from benchsuite.core import proc
from benchsuite.domains.system import inventory
from benchsuite.domains.system.hardware import (
    battery_health_pct,
    memory_type,
    public_wifi,
    tables,
)


def test_memory_type_from_smbios() -> None:
    assert memory_type(34) == "DDR5"
    assert memory_type(35) == "LPDDR5"
    assert memory_type(None) is None
    assert memory_type(99) == "SMBIOS 99"  # unknown codes are shown, not guessed


def test_wifi_private_fields_are_dropped() -> None:
    wifi = {
        "SSID": "home",
        "AP BSSID": "aa",
        "Physical address": "x",
        "Radio type": "802.11ax",
        "Signal": "57%",
    }
    assert public_wifi(wifi) == {"Radio type": "802.11ax", "Signal": "57%"}


def test_battery_health_needs_both_capacities() -> None:
    assert battery_health_pct({"full_charge_mwh": 40, "design_capacity_mwh": 50}) == 80.0
    assert battery_health_pct({"full_charge_mwh": 40}) is None


def test_macos_cpu_name_comes_from_sysctl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inventory.sys, "platform", "darwin")
    monkeypatch.setattr(
        inventory.proc,
        "run",
        lambda args, **kwargs: proc.ProcResult(tuple(args), 0, "Apple M1 Pro\n", "", 0.01),
    )
    assert inventory.cpu_name() == "Apple M1 Pro"


def test_macos_cpu_name_refuses_empty_or_failed_sysctl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(inventory.sys, "platform", "darwin")
    monkeypatch.setattr(
        inventory.proc,
        "run",
        lambda args, **kwargs: proc.ProcResult(tuple(args), 0, " \n", "", 0.01),
    )
    with pytest.raises(RuntimeError, match="returned nothing"):
        inventory.cpu_name()

    def failed(_args: list[str], **_kwargs: object) -> proc.ProcResult:
        raise proc.ProcessError("sysctl failed")

    monkeypatch.setattr(inventory.proc, "run", failed)
    with pytest.raises(proc.ProcessError, match="sysctl failed"):
        inventory.cpu_name()


def test_cpu_name_uses_platform_outside_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inventory.sys, "platform", "linux")
    monkeypatch.setattr(inventory.platform, "processor", lambda: "x86_64")
    assert inventory.cpu_name() == "x86_64"


def test_tables_join_inventory_and_hardware() -> None:
    win = {
        "cpu": {"name": "CPU X", "cores": 8},
        "memory": {"modules": [{"slot": "A", "capacity_gb": 8, "smbios_memory_type": 26}]},
        "gpus": [{"name": "GPU Y", "driver_version": "1"}],
        "power": {"battery": {}},
    }
    hw = {"gpu_adapters": [{"name": "GPU Y", "vram_mb": 8192}], "memory_slots": {"slots_total": 4}}
    out = tables(win, hw, ["AVX2"])
    assert out["cpu"][0]["instructions"] == ["AVX2"]
    assert (
        out["memory_modules"][0]["type"] == "DDR4" and out["memory_modules"][0]["slots_total"] == 4
    )
    assert out["gpus"][0]["vram_mb"] == 8192
    assert "battery" not in out and "monitors" not in out  # empty sections are omitted
