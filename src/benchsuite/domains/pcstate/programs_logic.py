"""Pure logic of pcstate.programs: where a program lives, which use evidence belongs to it,
and whether it is a removal candidate. No I/O: unit-tested on synthetic inputs.

Heuristic (stated in the report): "last use" is the newest of UserAssist (launched from
Explorer/Start/taskbar), Prefetch (any start, admin only) and "running now"; the newest
modification of its executables is weaker evidence (updates also write them) and never makes
a program "used", it only makes the verdict uncertain.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from benchsuite.core.i18n import T, Text, UserText
from benchsuite.domains.pcstate.common import expand, is_under, norm, path_rules
from benchsuite.domains.pcstate.installed import InstalledProgram
from benchsuite.domains.pcstate.leftovers import normalize
from benchsuite.domains.pcstate.userassist import Evidence
from benchsuite.parameters.pcstate import (
    DEPENDENCY_NAME_PATTERNS,
    DEPENDENCY_PUBLISHER_PATTERNS,
    LEFTOVER_MIN_TOKEN_LEN,
)

# Folders too broad to stand for one program (an installer that registers C:\Program Files
# as its location would otherwise "own" every program below it).
BROAD_FOLDERS = (
    "%SystemDrive%\\",
    "%ProgramW6432%",
    "%ProgramFiles%",
    "%ProgramFiles(x86)%",
    "%ProgramData%",
    "%USERPROFILE%",
    "%APPDATA%",
    "%LOCALAPPDATA%",
    "%LOCALAPPDATA%\\Programs",
    "%ProgramFiles%\\Common Files",
    "%ProgramFiles(x86)%\\Common Files",
)
_DEP_NAME = re.compile("|".join(DEPENDENCY_NAME_PATTERNS), re.IGNORECASE)
_DEP_PUBLISHER = re.compile("|".join(DEPENDENCY_PUBLISHER_PATTERNS), re.IGNORECASE)

# Verdicts (catalog keys); a removal candidate is UNUSED (with its days) or NEVER.
DEPENDENCY = T("pcstate.programs.verdict.dependency")
USED = T("pcstate.programs.verdict.used")
BACKGROUND = T("pcstate.programs.verdict.background")
UNUSED_KEY = "pcstate.programs.verdict.unused"
NEVER = T("pcstate.programs.verdict.never")
RECENT_INSTALL = T("pcstate.programs.verdict.recent_install")
RECENT_FILES = T("pcstate.programs.verdict.recent_files")
UNKNOWN_FOLDER = T("pcstate.programs.verdict.unknown_folder")
NO_EXE = T("pcstate.programs.verdict.no_exe")
NOT_SCANNED = T("pcstate.programs.verdict.not_scanned")
CANDIDATE_KEYS = frozenset({UNUSED_KEY, NEVER.key})
USAGE_RUNNING = T("pcstate.programs.usage.running")
USAGE_PREFETCH = "Prefetch"


@dataclass(frozen=True)
class ProgramView:
    program: InstalledProgram
    store_family: str | None  # Store apps: PackageFamilyName (UserAssist records the AUMID)
    folder: str | None
    size_bytes: int | None
    size_source: UserText
    exes: frozenset[str]  # executable file names (lowercase) found in the folder
    files_modified: datetime | None  # newest executable modification (weak evidence)
    scanned: bool = True  # False: folder absent, unreadable or not fully walked in time


@dataclass(frozen=True)
class Usage:
    last_used: datetime | None
    source: UserText | None
    runs: int | None
    running: bool
    at_startup: bool


def broad_folders() -> frozenset[str]:
    return frozenset(norm(p) for p in (expand(f) for f in BROAD_FOLDERS) if p)


def program_folder(
    p: InstalledProgram, os_roots: Sequence[str], too_broad: frozenset[str]
) -> str | None:
    """InstallLocation, else the folder of DisplayIcon; never an OS or too broad folder."""
    for candidate in (p.location, path_rules(p.icon).dirname(p.icon) if p.icon else None):
        if not candidate or not path_rules(candidate).isabs(candidate):
            continue
        if norm(candidate) in too_broad or is_under(candidate, os_roots):
            continue
        return candidate
    return None


def is_dependency(p: InstalledProgram) -> bool:
    return bool(_DEP_NAME.search(p.name) or (p.publisher and _DEP_PUBLISHER.search(p.publisher)))


def _owns(view: ProgramView, target: str) -> bool:
    if view.store_family and target.lower().startswith(view.store_family.lower() + "!"):
        return True
    return (
        bool(view.folder)
        and path_rules(target).isabs(target)
        and is_under(target, [view.folder or ""])
    )


def _shortcut_matches(view: ProgramView, target: str) -> bool:
    r"""A launched shortcut ("...\Visual Studio Code.lnk") whose name is (part of) the
    program's display name: weaker than a path match, labelled as such."""
    if not target.lower().endswith(".lnk"):
        return False
    name = normalize(path_rules(target).basename(target)[: -len(".lnk")])
    program = normalize(view.program.name)
    return len(name) >= LEFTOVER_MIN_TOKEN_LEN and (name == program or name in program)


def usage_for(
    view: ProgramView,
    userassist: Iterable[Evidence],
    prefetch: Mapping[str, datetime],
    running_exes: Iterable[str],
    startup_exes: Iterable[str],
    now: datetime,
) -> Usage:
    best: tuple[datetime, UserText, int | None] | None = None
    for e in userassist:
        if not e.last_used or (best is not None and e.last_used <= best[0]):
            continue
        if _owns(view, e.target):
            best = (e.last_used, e.source, e.runs)
        elif _shortcut_matches(view, e.target):
            best = (e.last_used, T("pcstate.programs.usage.shortcut", source=e.source), e.runs)
    for exe in view.exes:
        when = prefetch.get(exe)
        if when and (best is None or when > best[0]):
            best = (when, USAGE_PREFETCH, None)
    running = any(_owns(view, p) for p in running_exes if p)
    if running:
        best = (now, USAGE_RUNNING, best[2] if best else None)
    at_startup = any(_owns(view, p) for p in startup_exes if p)
    if best is None:
        return Usage(None, None, None, running, at_startup)
    return Usage(best[0], best[1], best[2], running, at_startup)


def verdict(view: ProgramView, usage: Usage, now: datetime, unused_days: int) -> Text:
    if is_dependency(view.program):
        return DEPENDENCY
    if usage.last_used is not None and (now - usage.last_used).days <= unused_days:
        return USED
    if usage.at_startup:
        return BACKGROUND
    installed = view.program.install_date
    if installed and (now.date() - datetime.fromisoformat(installed).date()).days <= unused_days:
        return RECENT_INSTALL
    if view.files_modified and (now - view.files_modified).days <= unused_days:
        return RECENT_FILES
    if usage.last_used is not None:
        return T("pcstate.programs.verdict.unused", days=(now - usage.last_used).days)
    if view.store_family is None and view.folder is None:
        return UNKNOWN_FOLDER
    if view.store_family is None and not view.scanned and not view.exes:
        return NOT_SCANNED
    if view.store_family is None and not view.exes:
        # Plugins, sample libraries and runtimes are loaded by other programs: their use
        # leaves no trace of their own, so "never used" cannot be claimed.
        return NO_EXE
    return NEVER


def is_candidate(state: Text) -> bool:
    return state.key in CANDIDATE_KEYS
