"""Shared helpers of the PC-state scan: paths, OS classification, publishers, command lines."""

from __future__ import annotations

import ntpath
import os
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

from benchsuite.core import proc
from benchsuite.core.footprint import ENV_USER_TEMP
from benchsuite.core.i18n import T, Text, UserText
from benchsuite.core.model import Finding, Severity
from benchsuite.core.paths import repo_root
from benchsuite.core.proc import as_list
from benchsuite.parameters.pcstate import (
    DARWIN_OS_DIRS,
    LINUX_OS_DIRS,
    STARTUP_TIMEOUT_S,
    WINDOWS_OS_DIRS,
)

AREA = "pcstate"
NATIVE = repo_root() / "native" / "windows"
_UNRESOLVED_VAR = re.compile(r"%[^%\\/]+%")


_EXE_QUOTED = re.compile(r'^\s*"([^"]+)"')
_EXE_BARE = re.compile(r"^\s*(\S.*?\.(?:exe|com|bat|cmd|ps1|vbs|lnk))(?=\s|$|,)", re.IGNORECASE)


_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]|^\\\\|^\{[0-9A-Fa-f-]+\}\\|%[^%\\/]+%")


def path_rules(path: str) -> ModuleType:
    """The path module for this text: Windows rules for Windows paths on any host (recorded
    registry and event data), the host's rules otherwise."""
    return ntpath if _WINDOWS_PATH.search(path) else os.path


def expand(path: str) -> str | None:
    """Expand %VARS% and ~; None when a variable is not defined on this machine."""
    # During a run TEMP points inside `.bench`: the user's own folder is the one to inspect.
    user_temp = os.environ.get(ENV_USER_TEMP)
    path = path.replace("%TEMP%", user_temp) if user_temp else path
    rules = path_rules(path)
    text = str(rules.expanduser(rules.expandvars(path)))
    return None if _UNRESOLVED_VAR.search(text) else text


def norm(path: str) -> str:
    """Comparable form of a path (case and separators, as the OS compares them)."""
    rules = path_rules(path)
    return str(rules.normcase(rules.normpath(path)))


def is_under(path: str, roots: Iterable[str]) -> bool:
    p = norm(path)
    for root in roots:
        r = norm(root).rstrip(r"\/")
        if p == r or p.startswith(r + path_rules(root).sep):
            return True
    return False


def os_dirs(os_name: str) -> tuple[str, ...]:
    """Folders whose executables count as the operating system (assumption, see parameters)."""
    raw = {"windows": WINDOWS_OS_DIRS, "linux": LINUX_OS_DIRS, "darwin": DARWIN_OS_DIRS}[os_name]
    return tuple(norm(e) for e in (expand(r) for r in raw) if e)


def is_microsoft(publisher: str | None) -> bool:
    return bool(publisher) and "microsoft" in (publisher or "").lower()


def gb(n_bytes: float) -> float:
    return round(n_bytes / 1e9, 2)


def exe_from_command(command: str) -> str | None:
    """The program a command line starts (quoted path, or the text up to the extension).

    `rundll32.exe x.dll,Entry` returns rundll32; arguments are never executed, only parsed.
    """
    text = expand(command.strip()) or command.strip()
    m = _EXE_QUOTED.match(text) or _EXE_BARE.match(text)
    if m:
        return m.group(1).strip()
    first = text.split(" ")[0] if text else ""
    return first or None


def joined(parts: Sequence[Text]) -> UserText:
    """Texts joined with "; " as one text ("" for none): nested, so each part stays a key."""
    if not parts:
        return ""
    out = parts[0]
    for part in parts[1:]:
        out = T("pcstate.common.join", first=out, second=part)
    return out


def collection_finding(bench: str, errors: Sequence[str], admin_hint: bool) -> list[Finding]:
    """Data that could not be read is never hidden: one INFO finding lists it."""
    if not errors:
        return []
    return [
        Finding(
            f"{bench}.partial",
            Severity.INFO,
            AREA,
            T("pcstate.common.finding.partial.message", count=len(errors)),
            evidence="; ".join(errors[:8]),
            recommendation=T("pcstate.common.finding.partial.recommendation_admin")
            if admin_hint
            else T("pcstate.common.finding.partial.recommendation_permissions"),
            source=T("pcstate.common.finding.partial.source"),
        )
    ]


def file_publishers(paths: Iterable[str], work_dir: Path, raw_dir: Path) -> dict[str, Any]:
    """CompanyName of each executable (Windows FileVersionInfo); {} on other systems.

    Returns {"publishers": {norm(path): company or None}, "errors": [...]}. The list of paths is
    passed through a file, never on a command line.
    """
    unique = sorted({p for p in paths if p})
    if sys.platform != "win32" or not unique:
        return {"publishers": {}, "errors": []}
    list_file = work_dir / "pcstate_paths.txt"
    list_file.write_text("\n".join(unique), encoding="utf-8")
    data = proc.powershell_json(
        NATIVE / "pcstate_filemeta.ps1",
        ["-ListFile", str(list_file)],
        timeout_s=STARTUP_TIMEOUT_S,
        log_to=raw_dir / "pcstate_filemeta.log",
    )
    publishers = {norm(i["path"]): i.get("company") for i in as_list(data.get("files"))}
    return {"publishers": publishers, "errors": list(as_list(data.get("collection_errors")))}
