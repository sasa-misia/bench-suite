"""integrity.libraries: shared libraries (Visual C++, DirectX, .NET...) and libraries that
installed programs need to start and that are nowhere to be found."""

from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.integrity import pe_imports
from benchsuite.domains.integrity.common import REPAIR_WINDOWS, finding, not_read
from benchsuite.domains.pcstate.installed import InstalledProgram, read_uninstall
from benchsuite.parameters.integrity import (
    API_SET_PREFIXES,
    DOTNET_48_RELEASE,
    LIBRARIES_TIME_S,
    MAX_EXES_PER_PROGRAM,
    MAX_LISTED,
    MAX_PROGRAM_FILES,
    RUNTIMES,
    SIDE_BY_SIDE,
)

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # the benchmark is Windows-only

RUNTIME_TEXT = {
    "ucrt": T("integrity.runtime.ucrt"),
    "direct3d_11": T("integrity.runtime.direct3d_11"),
    "direct3d_12": T("integrity.runtime.direct3d_12"),
    "shader_compiler": T("integrity.runtime.shader_compiler"),
    "media_foundation": T("integrity.runtime.media_foundation"),
    "vc_runtime": T("integrity.runtime.vc_runtime"),
    "vc_library": T("integrity.runtime.vc_library"),
    "vulkan": T("integrity.runtime.vulkan"),
    "opencl": T("integrity.runtime.opencl"),
    "directx_9": T("integrity.runtime.directx_9"),
    "xinput_1_3": T("integrity.runtime.xinput_1_3"),
}
IMPLIED_SUFFIXES = (".dll", ".cpl", ".drv")
LIBRARY_SUFFIXES = (".dll", ".drv", ".ocx", ".exe")
NOT_MAIN_PROGRAMS = re.compile("unins|setup|update|crash", re.IGNORECASE)


@dataclass(frozen=True)
class System:
    """Where Windows looks for libraries, besides the program's own folder."""

    folder_64: Path
    folder_32: Path
    others: tuple[Path, ...]  # %SystemRoot% and PATH
    side_by_side: tuple[str, ...]  # WinSxS folder names, lower case

    def has(self, library: str, is_64bit: bool) -> bool:
        if "." not in library:  # the loader completes the name; Windows ships some as .cpl, .drv
            return any(self.has(library + suffix, is_64bit) for suffix in IMPLIED_SUFFIXES)
        if library.startswith(API_SET_PREFIXES):
            return True
        own = self.folder_64 if is_64bit else self.folder_32
        if any((folder / library).is_file() for folder in (own, *self.others)):
            return True
        return any(
            re.match(pattern, library) and any(fragment in n for n in self.side_by_side)
            for pattern, fragment in SIDE_BY_SIDE.items()
        )


@dataclass(frozen=True)
class Checked:
    broken: list[dict[str, Any]]  # program, missing libraries, path
    programs: int
    not_reached: int  # time limit
    errors: list[str]


def this_system() -> System:
    root = Path(os.environ.get("SYSTEMROOT", "C:\\Windows"))
    path = [Path(p.strip('"')) for p in os.environ.get("PATH", "").split(os.pathsep) if p.strip()]
    store = root / "WinSxS"
    names = (n.lower() for n in os.listdir(store)) if store.is_dir() else ()
    visual_c = tuple(n for n in names if any(f in n for f in SIDE_BY_SIDE.values()))
    return System(root / "System32", root / "SysWOW64", (root, *path), visual_c)


class NotCheckedError(Exception):
    """A program whose libraries could not be judged, with the reason."""


def own_libraries(folder: Path) -> set[str]:
    """Every library below the program's folder; a folder too big to list is not judged."""
    names: set[str] = set()
    seen = 0
    for _root, _dirs, files in os.walk(folder):
        seen += len(files)
        if seen > MAX_PROGRAM_FILES:
            raise NotCheckedError(f"{folder}: more than {MAX_PROGRAM_FILES} files")
        names.update(f.lower() for f in files if f.lower().endswith(LIBRARY_SUFFIXES))
    return names


def missing_libraries(exe: Path, system: System) -> list[str]:
    imports = pe_imports.read(exe)
    unknown = [n for n in imports.libraries if not system.has(n, imports.is_64bit)]
    if not unknown:
        return []
    own = own_libraries(exe.parent)
    return [n for n in unknown if n not in own]


def program_exes(p: InstalledProgram, limit: int) -> list[Path]:
    """The program's main executables: its icon's, then the biggest ones in its folder."""
    found: list[Path] = []
    if p.icon and p.icon.lower().endswith(".exe"):
        found.append(Path(p.icon))
    if p.location and Path(p.location).is_dir():
        found += sorted(Path(p.location).glob("*.exe"), key=lambda f: -f.stat().st_size)
    main = [f for f in dict.fromkeys(found) if not NOT_MAIN_PROGRAMS.search(f.name)]
    return [f for f in main if f.is_file()][:limit]


def check_programs(
    programs: Iterable[InstalledProgram], system: System, limit: int, time_s: float
) -> Checked:
    start = time.monotonic()
    broken: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[Path] = set()
    checked = skipped = 0
    for p in programs:
        try:
            exes = [e for e in program_exes(p, limit) if e not in seen]
        except OSError as exc:  # protected folder
            errors.append(f"{p.name}: {exc}")
            continue
        seen.update(exes)
        if not exes:
            continue
        if time.monotonic() - start > time_s:
            skipped += 1
            continue
        judged = False
        for exe in exes:
            try:
                missing = missing_libraries(exe, system)
            except (pe_imports.PeError, NotCheckedError, OSError) as exc:
                errors.append(str(exc))
                continue
            judged = True
            if missing:
                broken.append({"program": p.name, "missing": missing, "path": str(exe)})
        checked += judged
    return Checked(broken, checked, skipped, errors)


def dotnet_release() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"
        ) as key:
            return int(winreg.QueryValueEx(key, "Release")[0])
    except FileNotFoundError:
        return None


def runtime_rows(system: System) -> tuple[list[dict[str, Any]], list[str]]:
    """State of each shared library, and the missing ones that belong to Windows itself."""
    rows: list[dict[str, Any]] = []
    broken: list[str] = []
    for name, (library, part_of_windows) in RUNTIMES.items():
        in_64, in_32 = ((f / library).is_file() for f in (system.folder_64, system.folder_32))
        rows.append({"library": RUNTIME_TEXT[name], "file": library, "x64": in_64, "x86": in_32})
        if part_of_windows and not in_64:
            broken.append(library)
    return rows, broken


def run(ctx: Context) -> Outcome:
    system = this_system()
    rows, broken = runtime_rows(system)
    findings: list[Finding] = []
    if broken:
        text = T("integrity.libraries.windows_missing", count=len(broken))
        evidence = ", ".join(broken)
        findings.append(
            finding("windows_libraries", Severity.CRITICAL, text, evidence, REPAIR_WINDOWS)
        )
    release = dotnet_release()
    if release is None or release < DOTNET_48_RELEASE:
        text = T("integrity.libraries.dotnet_old")
        todo = T("integrity.libraries.dotnet_todo")
        findings.append(finding("dotnet", Severity.INFO, text, f"Release={release}", todo))
    programs, errors = read_uninstall()
    ctx.progress(T("integrity.libraries.progress", count=len(programs)))
    result = check_programs(
        programs, system, ctx.param(MAX_EXES_PER_PROGRAM), ctx.param(LIBRARIES_TIME_S)
    )
    if result.broken:
        text = T("integrity.libraries.missing", count=len(result.broken))
        evidence = "; ".join(
            f"{m['program']}: {', '.join(m['missing'])}" for m in result.broken[:8]
        )
        todo = T("integrity.libraries.missing_todo")
        findings.append(finding("program_libraries", Severity.WARNING, text, evidence, todo))
    errors += result.errors
    if result.not_reached:
        errors.append(f"time limit reached: {result.not_reached} programs not checked")
    return Outcome(
        metrics=[
            Metric.of(
                "programs_checked",
                T("integrity.libraries.metric.checked"),
                "count",
                Better.INFO,
                result.programs,
            ),
            Metric.of(
                "programs_missing",
                T("integrity.libraries.metric.missing"),
                "count",
                Better.LOWER,
                len(result.broken),
            ),
        ],
        info={
            "dotnet_release": release,
            "runtimes": rows,
            "missing_libraries": result.broken[:MAX_LISTED],
        },
        findings=findings + not_read("integrity.libraries", errors),
    )
