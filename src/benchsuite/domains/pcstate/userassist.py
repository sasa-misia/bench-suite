"""Evidence of when programs were last used: UserAssist (Explorer launches, per user, no admin)
and Prefetch (every program start, admin only). Decoders are pure and unit-tested.

UserAssist records programs started from the Start menu, taskbar, Explorer or shortcuts; a
program started only by another program, a service or a scheduled task leaves no trace there.
"""

from __future__ import annotations

import codecs
import ntpath
import os
import struct
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from benchsuite.domains.pcstate.common import expand
from benchsuite.parameters.pcstate import (
    FILETIME_TICKS_PER_S,
    FILETIME_UNIX_EPOCH,
    KNOWN_FOLDER_ENV,
    USERASSIST_ENTRY_SIZE,
    USERASSIST_LAST_RUN_OFFSET,
    USERASSIST_RUN_COUNT_OFFSET,
)

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # every reader returns early outside Windows

UNIX_EPOCH = datetime.fromtimestamp(0, tz=UTC)
USERASSIST_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\UserAssist"
PREFETCH_DIR = "%SystemRoot%\\Prefetch"


@dataclass(frozen=True)
class Evidence:
    target: str  # full path of the program, or an AppUserModelID for Store apps
    last_used: datetime | None  # UTC
    runs: int | None
    source: str  # "UserAssist", "Prefetch"


def rot13(text: str) -> str:
    """UserAssist value names are ROT13-encoded (ASCII letters only; digits and symbols kept)."""
    return codecs.decode(text, "rot_13")


def filetime_to_datetime(filetime: int) -> datetime | None:
    """FILETIME (100 ns since 1601-01-01 UTC) to an aware UTC datetime.

    0 means "never"; values before 1970 or beyond datetime's range are not plausible last-run
    times (corrupt or placeholder values) and are treated as unknown, not as a date.
    """
    if filetime <= FILETIME_UNIX_EPOCH:
        return None
    try:
        return UNIX_EPOCH + timedelta(
            seconds=(filetime - FILETIME_UNIX_EPOCH) / FILETIME_TICKS_PER_S
        )
    except OverflowError:
        return None


def parse_count_value(data: bytes) -> tuple[int, datetime | None] | None:
    """(run count, last run) of a Windows 7+ UserAssist Count value; None for other layouts."""
    if len(data) < USERASSIST_ENTRY_SIZE:
        return None
    (runs,) = struct.unpack_from("<I", data, USERASSIST_RUN_COUNT_OFFSET)
    (filetime,) = struct.unpack_from("<Q", data, USERASSIST_LAST_RUN_OFFSET)
    return runs, filetime_to_datetime(filetime)


def resolve_known_folder(name: str, folders: Mapping[str, str] = KNOWN_FOLDER_ENV) -> str:
    """Replace a leading KNOWNFOLDERID GUID with the folder path ("{GUID}\\app.exe")."""
    head, sep, rest = name.partition("\\")
    env = folders.get(head.upper())
    if not sep or env is None:
        return name
    base = expand(env)
    return ntpath.join(base, rest) if base else name


def decode_entries(values: Mapping[str, bytes]) -> list[Evidence]:
    """UserAssist Count values (raw names → data) to evidence; session/counter entries skipped."""
    out = []
    for raw_name, data in values.items():
        parsed = parse_count_value(data)
        if parsed is None:
            continue
        runs, last = parsed
        name = rot13(raw_name)
        if name.startswith("UEME_") or (last is None and runs == 0):
            continue
        out.append(Evidence(resolve_known_folder(name), last, runs, "UserAssist"))
    return out


def read_userassist() -> tuple[list[Evidence], list[str]]:
    if sys.platform != "win32":
        return [], []
    out: list[Evidence] = []
    errors: list[str] = []
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, USERASSIST_KEY)
    except OSError as exc:
        return [], [f"UserAssist: {exc}"]
    with root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            guid = winreg.EnumKey(root, i)
            try:
                with winreg.OpenKey(root, guid + "\\Count") as k:
                    pairs = (winreg.EnumValue(k, j) for j in range(winreg.QueryInfoKey(k)[1]))
                    values = {n: d for n, d, _t in pairs if isinstance(d, bytes)}
            except FileNotFoundError:
                continue
            except OSError as exc:
                errors.append(f"UserAssist {guid}: {exc}")
                continue
            out += decode_entries(values)
    return out, errors


def parse_prefetch_name(file_name: str) -> str | None:
    """ "CHROME.EXE-1A2B3C4D.pf" → "chrome.exe"; None for other files."""
    if not file_name.lower().endswith(".pf"):
        return None
    exe, sep, _hash = file_name[: -len(".pf")].rpartition("-")
    return exe.lower() if sep and exe else None


def read_prefetch() -> tuple[dict[str, datetime], list[str]]:
    """Last start per executable name (newest .pf write); readable by administrators only."""
    folder = expand(PREFETCH_DIR)
    if sys.platform != "win32" or not folder:
        return {}, []
    out: dict[str, datetime] = {}
    try:
        with os.scandir(folder) as it:
            for entry in it:
                exe = parse_prefetch_name(entry.name)
                if exe is None:
                    continue
                when = datetime.fromtimestamp(entry.stat().st_mtime, tz=UTC)
                if exe not in out or when > out[exe]:
                    out[exe] = when
    except PermissionError:
        return {}, [f"Prefetch ({folder}): access denied, administrator required"]
    except OSError as exc:
        return {}, [f"Prefetch ({folder}): {exc}"]
    return out, []
