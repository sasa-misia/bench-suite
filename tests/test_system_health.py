from benchsuite.core.model import Severity
from benchsuite.core.proc import as_list
from benchsuite.domains.system.health import findings_for


def _ids(info: dict[str, object]) -> set[str]:
    return {f.id for f in findings_for(info)}


def test_no_windows_section_no_findings() -> None:
    assert findings_for({"portable": {}}) == []


def test_disk_problems_are_flagged() -> None:
    win = {
        "disks": [
            {
                "model": "SSD",
                "health": "Warning",
                "wear_pct": 90,
                "temperature_c": 75,
                "read_errors_total": 3,
            }
        ]
    }
    found = findings_for({"windows": win})
    assert {"system.disk_health", "system.disk_wear", "system.disk_temp", "system.disk_errors"} <= {
        f.id for f in found
    }
    assert next(f for f in found if f.id == "system.disk_health").severity == Severity.CRITICAL


def test_healthy_disk_and_missing_values_are_not_flagged() -> None:
    win = {
        "disks": [{"model": "SSD", "health": "Healthy", "wear_pct": None, "temperature_c": None}]
    }
    assert _ids({"windows": win}) == set()


def test_memory_and_power_rules() -> None:
    win = {
        "memory": {
            "modules": [{"capacity_gb": 16, "speed_mts": 6400, "configured_mts": 4800}],
            "pagefile_mb": 0,
        },
        "power": {"battery": {"full_charge_mwh": 30000, "design_capacity_mwh": 50000}},
        "volumes": [{"letter": "C", "size_gb": 500, "free_gb": 20}],
    }
    assert {
        "system.ram_single_module",
        "system.ram_below_rated",
        "system.no_pagefile",
        "system.battery_health",
        "system.low_free_space",
    } <= _ids({"windows": win})


def test_powershell_unrolled_arrays_are_normalised() -> None:
    """ConvertTo-Json writes one-element arrays as the bare element and empty ones as null."""
    assert as_list(None) == [] and as_list(2) == [2] and as_list([1, 2]) == [1, 2]
    win = {
        "security": {
            "vbs_status": 2,
            "vbs_services_running": 2,
            "antivirus": {"name": "AV", "realtime_on": True},
        },
        "disks": {"model": "SSD", "health": "Warning"},
        "problem_devices": None,
    }
    found = {f.id for f in findings_for({"windows": win})}
    assert {"system.vbs_on", "system.antivirus_realtime", "system.disk_health"} <= found
