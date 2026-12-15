"""Facts about the machine the runner needs to decide what can run (not the full inventory:
that is the `system.inventory` benchmark)."""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import platform
import re
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import psutil

from benchsuite.core import proc
from benchsuite.parameters.core import (
    LINUX_MACHINE_ID_FILES,
    MACHINE_ID_CHARS,
    MACHINE_ID_QUERY_TIMEOUT_S,
    WINDOWS_MACHINE_GUID_KEY,
)

if sys.platform == "win32":
    import winreg

log = logging.getLogger("bench.platform")


@dataclass(frozen=True)
class PlatformInfo:
    os: str  # "windows" | "linux" | "darwin"
    arch: str  # "x86_64" | "arm64"
    is_admin: bool
    logical_cpus: int
    physical_cpus: int | None  # None when the OS does not report physical cores

    hostname: str
    python: str
    # Short hash of the id of this operating system installation; None when the system does not
    # give one. Two Windows on two disks of one PC are two machines here: each is measured as
    # it is (its drivers, its settings), and each needs its own folder of results.
    machine_id: str | None = None

    @property
    def worker_count(self) -> int:
        """One worker per physical core; the logical CPU count when cores are not reported
        (`physical_cpus` is then None in run.json, so the substitution is visible)."""
        return self.physical_cpus if self.physical_cpus is not None else self.logical_cpus

    @property
    def key(self) -> str:
        return f"{self.os}-{self.arch}"


def _arch() -> str:
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        return "x86_64"
    if machine in ("arm64", "aarch64"):
        return "arm64"
    return machine


def _is_admin() -> bool:
    if sys.platform == "win32":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except OSError:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def _raw_machine_id() -> str:
    """The installation id the system keeps: MachineGuid on Windows, /etc/machine-id on Linux,
    IOPlatformUUID on macOS (the hardware: macOS has one system per Mac)."""
    if sys.platform == "win32":
        path, name = WINDOWS_MACHINE_GUID_KEY
        access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, access) as key:
            return str(winreg.QueryValueEx(key, name)[0])
    if sys.platform == "darwin":
        out = proc.run(
            ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
            timeout_s=MACHINE_ID_QUERY_TIMEOUT_S,
        ).stdout
        found = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
        if found is None:
            raise OSError("IOPlatformUUID not in the output of ioreg")
        return found.group(1)
    for file in LINUX_MACHINE_ID_FILES:
        try:
            value = Path(file).read_text(encoding="ascii").strip()
        except OSError:
            continue
        if value and value != "uninitialized":  # systemd's value before the first boot
            return value
    raise OSError(f"none of {', '.join(LINUX_MACHINE_ID_FILES)} is readable")


def machine_id() -> str | None:
    """Only a hash is kept: the raw id identifies the installation to other software.
    Assumption: each installation has its own id; a disk image cloned without resetting it
    (sysprep on Windows) gives two PCs the same id, and their runs would share a folder."""
    try:
        raw = _raw_machine_id()
    except (OSError, proc.ProcessError) as exc:
        log.warning("machine id not readable: %s", exc)
        return None
    if not raw:
        log.warning("machine id is empty")
        return None
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:MACHINE_ID_CHARS]


@cache
def current() -> PlatformInfo:
    os_name = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, "linux")
    logical = psutil.cpu_count(logical=True)
    physical = psutil.cpu_count(logical=False)
    if logical is None:
        raise RuntimeError("cannot determine the number of logical CPUs")
    return PlatformInfo(
        os=os_name,
        arch=_arch(),
        is_admin=_is_admin(),
        logical_cpus=logical,
        physical_cpus=physical,
        hostname=platform.node() or "unknown-host",
        python=platform.python_version(),
        machine_id=machine_id(),
    )
