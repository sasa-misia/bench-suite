"""Facts about the machine the runner needs to decide what can run (not the full inventory:
that is the `system.inventory` benchmark)."""

from __future__ import annotations

import ctypes
import os
import platform
import sys
from dataclasses import dataclass
from functools import cache

import psutil


@dataclass(frozen=True)
class PlatformInfo:
    os: str  # "windows" | "linux" | "darwin"
    arch: str  # "x86_64" | "arm64"
    is_admin: bool
    logical_cpus: int
    physical_cpus: int | None  # None when the OS does not report physical cores

    hostname: str
    python: str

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
    )
