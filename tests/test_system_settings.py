"""system.settings: the problems and the useless tweaks found on two real studio PCs."""

from __future__ import annotations

from typing import Any

from benchsuite.core.model import Severity
from benchsuite.domains.system.settings import findings, rows

CLEAN: dict[str, Any] = {
    "cpu_vendor": "AuthenticAMD",
    "product_type": 1,
    "gpu_vendors": "Advanced Micro Devices, Inc.",
    "power": {"cpu_min_pct": 100, "unparked_cores_pct": 100, "cpu_idle_disabled": 0,
              "usb_suspend": 0, "pcie_saving": 0},
    "multimedia": {"system_responsiveness": 20, "network_throttling": 10},
    "priority_separation": 2,
    "power_drivers": [{"name": "intelpep", "start": 0}],
    "running_services": [{"name": "ibtsiva", "title": "Intel Bluetooth"}],
    "wifi_connected": "One",
    "bluetooth_radios": "One",
    "collection_errors": [],
}  # fmt: skip


def _ids(**changed: Any) -> dict[str, Severity]:
    return {f.id.removeprefix("system."): f.severity for f in findings({**CLEAN, **changed})}


def test_clean_pc_has_no_findings() -> None:
    assert _ids() == {}


def test_studio_pcs_problems_are_found() -> None:
    services = [{"name": "dptftcs", "title": "Intel DTT"}, {"name": "JHI_SERVICE", "title": None}]
    got = _ids(
        power={**CLEAN["power"], "cpu_min_pct": 5, "usb_suspend": 1},
        running_services=services,
        wifi_connected=["Intel AX200", "USB dongle"],
        bluetooth_radios=["Intel", "Generic"],
    )
    assert got == {
        "power_saving_ac": Severity.INFO,
        "two_wifi": Severity.WARNING,
        "two_bluetooth": Severity.WARNING,
        "other_vendor_services": Severity.INFO,
    }
    assert "other_vendor_services" not in _ids(cpu_vendor="GenuineIntel", running_services=services)
    # An Intel graphics card in an AMD PC makes the Intel services legitimate.
    assert _ids(gpu_vendors=["Intel Corporation"], running_services=services) == {}


def test_tweaks_are_judged_by_what_they_do() -> None:
    assert _ids(
        multimedia={"system_responsiveness": 0, "network_throttling": -1}, priority_separation=38
    ) == {"tuning_no_benefit": Severity.INFO}
    assert _ids(power_drivers=[{"name": "intelpep", "start": 3}]) == {
        "tuning_harmful": Severity.WARNING
    }
    assert _ids(multimedia={"system_responsiveness": 100}) == {"tuning_harmful": Severity.WARNING}
    assert _ids(power={**CLEAN["power"], "cpu_idle_disabled": 1}) == {
        "tuning_harmful": Severity.WARNING
    }


def test_zero_is_the_strongest_saving_not_a_missing_value() -> None:
    for name in ("cpu_min_pct", "unparked_cores_pct"):
        assert "power_saving_ac" in _ids(power={**CLEAN["power"], name: 0})
        assert _ids(power={**CLEAN["power"], name: None}) == {}


def test_responsiveness_above_100_is_clamped_not_off() -> None:
    assert _ids(multimedia={"system_responsiveness": 150}) == {"tuning_no_benefit": Severity.INFO}


def test_unreadable_values_are_absent_not_judged() -> None:
    empty = dict.fromkeys(CLEAN)
    assert findings(empty) == [] and rows(empty) == []
    assert _ids(collection_errors=["cpu_min_pct: denied"]) == {"settings_partial": Severity.INFO}
