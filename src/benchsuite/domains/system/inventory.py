"""Machine inventory: what hardware and OS state a run was measured on."""

from __future__ import annotations

import platform
import sys
from typing import Any

import psutil

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.model import Outcome
from benchsuite.core.paths import repo_root
from benchsuite.core.proc import as_list
from benchsuite.domains.system import hardware
from benchsuite.domains.system.health import findings_for
from benchsuite.parameters.system import CPU_NAME_TIMEOUT_S, HARDWARE_TIMEOUT_S, INVENTORY_TIMEOUT_S


def cpu_name() -> str:
    """The CPU model: sysctl's brand string on macOS; standard library platform string elsewhere."""
    if sys.platform == "darwin":
        result = proc.run(
            ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], timeout_s=CPU_NAME_TIMEOUT_S
        )
        name = result.stdout.strip()
        if not name:
            raise RuntimeError("sysctl machdep.cpu.brand_string returned nothing")
        return name
    return platform.processor() or platform.machine()


def portable_inventory() -> dict[str, Any]:
    """Facts available on every OS through psutil and the standard library."""
    freq = psutil.cpu_freq()
    memory = psutil.virtual_memory()
    volumes = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue  # unmounted card readers and empty optical drives
        volumes.append(
            {
                "mount": part.mountpoint,
                "fs": part.fstype,
                "size_gb": round(usage.total / 1e9, 1),
                "free_gb": round(usage.free / 1e9, 1),
            }
        )
    return {
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
        },
        "cpu": {
            "name": cpu_name(),
            "cores": psutil.cpu_count(logical=False),
            "threads": psutil.cpu_count(),
            "max_mhz": round(freq.max) if freq and freq.max else None,
        },
        "memory": {"total_gb": round(memory.total / 1e9, 2)},
        "volumes_portable": volumes,
        "python": platform.python_version(),
    }


def run(ctx: Context) -> Outcome:
    info: dict[str, Any] = {"portable": portable_inventory()}
    features = hardware.cpu_features()
    if ctx.platform.os == "windows":
        scripts = repo_root() / "native" / "windows"
        info["windows"] = proc.powershell_json(
            scripts / "inventory.ps1",
            timeout_s=INVENTORY_TIMEOUT_S,
            log_to=ctx.raw_dir / "inventory.log",
        )
        info["hardware"] = proc.powershell_json(
            scripts / "hardware.ps1",
            timeout_s=HARDWARE_TIMEOUT_S,
            log_to=ctx.raw_dir / "hardware.log",
        )
        component_tables = hardware.tables(info["windows"], info["hardware"], features)
    else:
        component_tables = portable_tables(info["portable"], features)
    info["summary"] = summarize(info)
    info.update(component_tables)  # lists of rows: shown as tables in the report
    return Outcome(info=info, findings=findings_for(info))


def portable_tables(port: dict[str, Any], features: list[str] | None) -> dict[str, Any]:
    cpu = port["cpu"]
    return {
        "cpu": [
            {
                "model": cpu["name"],
                "cores": cpu["cores"],
                "threads": cpu["threads"],
                "max_mhz": cpu["max_mhz"],
                "instructions": features,
            }
        ],
        "volumes": port["volumes_portable"],
    }


def summarize(info: dict[str, Any]) -> dict[str, Any]:
    """One flat line of the main components, used as the machine's title in reports."""
    win = info.get("windows") or {}
    port = info["portable"]
    cpu = (win.get("cpu") or {}).get("name") or port["cpu"]["name"]
    gpus = [g["name"] for g in as_list(win.get("gpus")) if g.get("name")]
    modules = as_list((win.get("memory") or {}).get("modules"))
    speeds = sorted({m.get("configured_mts") for m in modules if m.get("configured_mts")})
    computer = win.get("computer") or {}
    return {
        "computer": " ".join(x for x in (computer.get("manufacturer"), computer.get("model")) if x)
        or None,
        "cpu": cpu,
        "gpus": gpus,
        "ram_gb": port["memory"]["total_gb"],
        "ram_modules": len(modules) if modules else None,
        "ram_mts": speeds or None,
        "os": (win.get("os") or {}).get("caption") or port["os"]["system"],
        "os_build": (win.get("os") or {}).get("version") or port["os"]["release"],
    }
