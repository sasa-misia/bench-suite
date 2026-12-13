"""Tests of the pcstate installed-programs logic: Uninstall entries, UserAssist decoding,
FILETIME conversion, program ↔ evidence matching, removal candidates, leftover heuristic."""

from __future__ import annotations

import codecs
import os
import struct
from datetime import UTC, datetime, timedelta

import pytest

from benchtest.core.i18n import T, Text
from benchtest.domains.pcstate.installed import InstalledProgram, parse_entry
from benchtest.domains.pcstate.leftovers import candidates, matches, normalize, program_tokens
from benchtest.domains.pcstate.programs_logic import (
    DEPENDENCY,
    NEVER,
    NO_EXE,
    NOT_SCANNED,
    RECENT_INSTALL,
    UNKNOWN_FOLDER,
    USAGE_RUNNING,
    USED,
    ProgramView,
    Usage,
    is_candidate,
    program_folder,
    usage_for,
    verdict,
)
from benchtest.domains.pcstate.userassist import (
    Evidence,
    decode_entries,
    filetime_to_datetime,
    parse_count_value,
    parse_prefetch_name,
    resolve_known_folder,
    rot13,
)

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
EPOCH_DIFF_S = 11_644_473_600  # seconds from 1601-01-01 to 1970-01-01


def _filetime(when: datetime) -> int:
    return (int(when.timestamp()) + EPOCH_DIFF_S) * 10_000_000


def _ua_value(runs: int, last: datetime | None) -> bytes:
    data = bytearray(72)
    struct.pack_into("<I", data, 4, runs)
    struct.pack_into("<Q", data, 60, _filetime(last) if last else 0)
    return bytes(data)


def _program(
    name: str = "Tool", location: str | None = "C:\\Program Files\\Tool", **kw: object
) -> InstalledProgram:
    fields: dict[str, object] = {
        "name": name,
        "publisher": "Vendor",
        "version": "1.0",
        "install_date": None,
        "size_kb": None,
        "location": location,
        "icon": None,
        "source": "HKLM",
        "key": name,
    }
    fields.update(kw)
    return InstalledProgram(**fields)  # type: ignore[arg-type]


def _view(
    p: InstalledProgram,
    exes: tuple[str, ...] = ("tool.exe",),
    family: str | None = None,
    modified: datetime | None = None,
) -> ProgramView:
    return ProgramView(p, family, p.location, 10**9, "registro", frozenset(exes), modified)


# --- Uninstall entries ----------------------------------------------------------------------


def test_parse_entry_filters_components_and_updates() -> None:
    assert parse_entry({"DisplayName": "X", "SystemComponent": 1}, "HKLM", "k") is None
    assert parse_entry({"DisplayName": "X", "ParentKeyName": "Office"}, "HKLM", "k") is None
    assert (
        parse_entry({"DisplayName": "KB1", "ReleaseType": "Security Update"}, "HKLM", "k") is None
    )
    assert parse_entry({"Publisher": "nameless"}, "HKLM", "k") is None
    p = parse_entry(
        {
            "DisplayName": " App ",
            "InstallDate": "20250131",
            "EstimatedSize": 2048,
            "DisplayIcon": '"C:\\Program Files\\App\\app.exe",0',
            "InstallLocation": "",
        },
        "HKCU",
        "k",
    )
    assert p is not None
    assert (p.name, p.install_date, p.size_kb, p.icon, p.location) == (
        "App",
        "2025-01-31",
        2048,
        "C:\\Program Files\\App\\app.exe",
        None,
    )


@pytest.mark.parametrize("raw", ["31012025", "2025-01-31", "20251399", "", None])
def test_install_date_other_layouts_are_not_guessed(raw: object) -> None:
    p = parse_entry({"DisplayName": "A", "InstallDate": raw}, "HKLM", "k")
    assert p is not None and p.install_date is None


# --- UserAssist and Prefetch ----------------------------------------------------------------


def test_rot13_roundtrip_keeps_digits_and_symbols() -> None:
    assert rot13("P:\\Cebtenz Svyrf\\7-Mvc\\7mSZ.rkr") == "C:\\Program Files\\7-Zip\\7zFM.exe"


def test_filetime_conversion() -> None:
    assert filetime_to_datetime(0) is None
    assert filetime_to_datetime(_filetime(NOW)) == NOW
    assert filetime_to_datetime(1) is None  # before 1970: not a plausible last run
    assert filetime_to_datetime(2**63) is None  # corrupt value beyond datetime's range


def test_parse_count_value_layout() -> None:
    assert parse_count_value(_ua_value(42, NOW)) == (42, NOW)
    assert parse_count_value(b"\x00" * 16) is None  # pre-Windows 7 layout: not decoded


def test_decode_entries_resolves_known_folders(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ProgramW6432", "C:\\Program Files")
    values = {
        codecs.encode(
            "{6D809377-6AF0-444B-8957-A3773F02200E}\\Tool\\tool.exe", "rot_13"
        ): _ua_value(3, NOW),
        codecs.encode("UEME_CTLSESSION", "rot_13"): _ua_value(0, None),
        codecs.encode("never.exe", "rot_13"): _ua_value(0, None),
    }
    out = decode_entries(values)
    assert out == [
        Evidence(os.path.join("C:\\Program Files", "Tool\\tool.exe"), NOW, 3, "UserAssist")
    ]
    assert resolve_known_folder("{UNKNOWN}\\x.exe") == "{UNKNOWN}\\x.exe"


@pytest.mark.parametrize(
    ("name", "exe"),
    [
        ("CHROME.EXE-1A2B3C4D.pf", "chrome.exe"),
        ("MY-APP.EXE-0F0F0F0F.pf", "my-app.exe"),
        ("Layout.ini", None),
        ("NOHASH.pf", None),
    ],
)
def test_parse_prefetch_name(name: str, exe: str | None) -> None:
    assert parse_prefetch_name(name) == exe


# --- program ↔ evidence ---------------------------------------------------------------------


@pytest.mark.skipif(os.name != "nt", reason="Windows path rules")
def test_program_folder_rejects_broad_and_os_folders() -> None:
    broad = frozenset({os.path.normcase("c:\\program files")})
    roots = (os.path.normcase("c:\\windows"),)
    assert program_folder(_program(location="C:\\Program Files"), roots, broad) is None
    icon = _program(location=None, icon="C:\\Program Files\\Tool\\tool.exe")
    assert program_folder(icon, roots, broad) == "C:\\Program Files\\Tool"
    installer = _program(location=None, icon="C:\\Windows\\Installer\\{GUID}\\icon.exe")
    assert program_folder(installer, roots, broad) is None


@pytest.mark.skipif(os.name != "nt", reason="Windows path rules")
def test_usage_for_takes_the_newest_strong_evidence() -> None:
    view = _view(_program())
    ua = [
        Evidence(
            "C:\\PROGRAM FILES\\Tool\\bin\\tool.exe", NOW - timedelta(days=40), 5, "UserAssist"
        ),
        Evidence("C:\\Program Files\\Toolbox\\other.exe", NOW, 1, "UserAssist"),  # sibling folder
    ]
    u = usage_for(view, ua, {"tool.exe": NOW - timedelta(days=3)}, [], [], NOW)
    assert (u.last_used, u.source) == (NOW - timedelta(days=3), "Prefetch")
    running = usage_for(view, ua, {}, ["C:\\Program Files\\Tool\\tool.exe"], [], NOW)
    assert running.running and running.source == USAGE_RUNNING


def test_usage_for_store_aumid_and_shortcut() -> None:
    store = _view(_program("Claude", location=None), family="Claude_pzs8sxrjxfjjc")
    u = usage_for(
        store, [Evidence("Claude_pzs8sxrjxfjjc!Claude", NOW, 20, "UserAssist")], {}, [], [], NOW
    )
    assert u.source == "UserAssist"
    code = _view(_program("Microsoft Visual Studio Code (User)", location=None))
    lnk = Evidence("{9E3995AB}\\TaskBar\\Visual Studio Code.lnk", NOW, 3, "UserAssist")
    assert usage_for(code, [lnk], {}, [], [], NOW).source == T(
        "pcstate.programs.usage.shortcut", source="UserAssist"
    )


@pytest.mark.parametrize(
    ("program", "exes", "last_days", "expected"),
    [
        (
            _program("Microsoft Visual C++ 2015-2022 Redistributable (x64)"),
            ("x.exe",),
            None,
            DEPENDENCY,
        ),
        (
            _program("Realtek Audio Console", publisher="Realtek Semiconductor"),
            ("x.exe",),
            None,
            DEPENDENCY,
        ),
        (_program(), ("tool.exe",), 10, USED),
        (_program(), ("tool.exe",), 400, T("pcstate.programs.verdict.unused", days=400)),
        (_program(), ("tool.exe",), None, NEVER),
        (_program(), (), None, NO_EXE),
        (_program(location=None), (), None, UNKNOWN_FOLDER),
        (_program(name="Timed out"), (), None, NOT_SCANNED),
        (_program(install_date="2026-11-30"), ("tool.exe",), None, RECENT_INSTALL),
    ],
)
def test_verdict(
    program: InstalledProgram, exes: tuple[str, ...], last_days: int | None, expected: Text
) -> None:
    last = NOW - timedelta(days=last_days) if last_days is not None else None
    usage = Usage(last, "UserAssist" if last else None, None, False, False)
    view = _view(program, exes)
    if program.name == "Timed out":
        view = ProgramView(program, None, program.location, None, "n/d", frozenset(), None, False)
    state = verdict(view, usage, NOW, 180)
    assert state == expected
    candidates_ = ("pcstate.programs.verdict.unused", "pcstate.programs.verdict.never")
    assert is_candidate(state) == (expected.key in candidates_)


# --- leftover heuristic ---------------------------------------------------------------------


def test_leftover_matching_rule() -> None:
    programs = [
        _program(
            "Native Instruments Kontakt 7",
            publisher="Native Instruments",
            location="C:\\Program Files\\Native Instruments\\Kontakt 7",
        ),
        _program(
            "REAPER (x64)",
            publisher="Cockos Incorporated",
            location="C:\\Program Files\\REAPER (x64)",
        ),
    ]
    tokens = program_tokens(programs, extra_names=["Claude"])
    assert normalize("REAPER (x64)") == "reaperx64"
    assert (
        matches("Kontakt 7", tokens)
        and matches("REAPER", tokens)
        and matches("Claude-Data", tokens)
    )
    assert matches("Cockos", tokens)  # publisher first word
    assert not matches("MicroMusic", tokens)
    assert matches("NI", tokens) is False  # too short for substrings, no exact token


@pytest.mark.skipif(os.name != "nt", reason="Windows path rules")
def test_leftover_candidates_exclude_system_and_in_use() -> None:
    tokens = program_tokens([_program("Tool")])
    folders = [
        "C:\\Program Files\\Microsoft",
        "C:\\Program Files\\OldApp",
        "C:\\Program Files\\Busy",
    ]
    in_use = ["C:\\Program Files\\Busy\\busy.exe"]
    assert candidates(folders, tokens, in_use) == ["C:\\Program Files\\OldApp"]
