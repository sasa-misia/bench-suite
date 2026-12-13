"""Installed programs from the Windows Uninstall registry keys (read-only, winreg).

Shared by pcstate.disk_usage (leftover heuristic) and pcstate.programs (inventory).
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # every reader returns early outside Windows

UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
UNINSTALL_WOW = r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"
# Entries that are parts of another program, not programs the user installed.
UPDATE_RELEASE_TYPES = frozenset({"update", "hotfix", "security update", "service pack"})


@dataclass(frozen=True)
class InstalledProgram:
    name: str
    publisher: str | None
    version: str | None
    install_date: str | None  # ISO yyyy-mm-dd, None when absent or not a date
    size_kb: int | None  # EstimatedSize as declared by the installer
    location: str | None  # InstallLocation
    icon: str | None  # DisplayIcon path (",index" removed)
    source: str  # registry view, or "Store"
    key: str


def _iso_date(raw: Any) -> str | None:
    """InstallDate "yyyymmdd" to ISO; other layouts (ddmmyyyy, free text) are not guessed."""
    text = str(raw or "").strip()
    if not text.isdigit():
        return None
    try:
        return datetime.strptime(text, "%Y%m%d").date().isoformat()
    except ValueError:
        return None


def _text(raw: Any) -> str | None:
    text = str(raw).strip().strip('"') if raw is not None else ""
    return text or None


def parse_entry(values: Mapping[str, Any], source: str, key: str) -> InstalledProgram | None:
    """A program the user installed, or None for components, updates and nameless entries."""
    name = _text(values.get("DisplayName"))
    if not name or values.get("SystemComponent") == 1 or values.get("ParentKeyName"):
        return None
    if str(values.get("ReleaseType") or "").lower() in UPDATE_RELEASE_TYPES:
        return None
    size = values.get("EstimatedSize")
    icon = _text(values.get("DisplayIcon"))
    return InstalledProgram(
        name=name,
        publisher=_text(values.get("Publisher")),
        version=_text(values.get("DisplayVersion")),
        install_date=_iso_date(values.get("InstallDate")),
        size_kb=size if isinstance(size, int) and size > 0 else None,
        location=_text(values.get("InstallLocation")),
        icon=icon.split(",")[0].strip().strip('"') if icon else None,
        source=source,
        key=key,
    )


def dedupe(programs: list[InstalledProgram]) -> list[InstalledProgram]:
    """The same program registered in two views (32/64-bit) is listed once."""
    seen: dict[tuple[str, str | None], InstalledProgram] = {}
    for p in programs:
        seen.setdefault((p.name.lower(), p.version), p)
    return sorted(seen.values(), key=lambda p: p.name.lower())


def read_uninstall() -> tuple[list[InstalledProgram], list[str]]:
    """Programs from HKLM (64 and 32-bit views) and HKCU; errors are returned, not hidden."""
    if sys.platform != "win32":
        return [], []
    views = (
        (winreg.HKEY_LOCAL_MACHINE, UNINSTALL, "HKLM"),
        (winreg.HKEY_LOCAL_MACHINE, UNINSTALL_WOW, "HKLM32"),
        (winreg.HKEY_CURRENT_USER, UNINSTALL, "HKCU"),
    )
    out: list[InstalledProgram] = []
    errors: list[str] = []
    for hive, path, label in views:
        try:
            root = winreg.OpenKey(hive, path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            errors.append(f"{label}\\{path}: {exc}")
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                sub = winreg.EnumKey(root, i)
                try:
                    with winreg.OpenKey(root, sub) as k:
                        pairs = (winreg.EnumValue(k, j) for j in range(winreg.QueryInfoKey(k)[1]))
                        values = {name: data for name, data, _type in pairs}
                except OSError as exc:
                    errors.append(f"{label}\\{sub}: {exc}")
                    continue
                program = parse_entry(values, label, sub)
                if program:
                    out.append(program)
    return dedupe(out), errors


STORE_REPOSITORY = (
    r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion"
    r"\AppModel\Repository\Packages"
)


def read_store_names() -> tuple[list[str], list[str]]:
    """Names of the Store packages known to this user (package name and display name).

    Fast registry read used only to match folder names (leftover heuristic): it may include
    packages staged but no longer installed, which can only hide a leftover, never invent one.
    The authoritative list (Get-AppxPackage) is read by pcstate.programs.
    """
    if sys.platform != "win32":
        return [], []
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, STORE_REPOSITORY)
    except FileNotFoundError:
        return [], []
    except OSError as exc:
        return [], [f"store packages: {exc}"]
    names: list[str] = []
    with root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            package_id = winreg.EnumKey(root, i)
            names.append(package_id.split("_")[0])
            try:
                with winreg.OpenKey(root, package_id) as k:
                    display = winreg.QueryValueEx(k, "DisplayName")[0]
            except OSError:
                continue  # no DisplayName value: the package name above is enough
            if isinstance(display, str) and not display.startswith("ms-resource:"):
                names.append(display)
    return names, []
