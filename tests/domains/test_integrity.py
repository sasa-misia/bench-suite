"""Integrity checks: signatures to findings, PE imports, library search, package databases."""

from __future__ import annotations

import dataclasses
import struct
import sys
from datetime import datetime
from pathlib import Path

import pytest

from benchsuite.core import signatures
from benchsuite.core.model import Severity
from benchsuite.core.proc import windows_powershell_env
from benchsuite.core.signatures import Signature
from benchsuite.domains.integrity import components, libraries, pe_imports, system_scan
from benchsuite.domains.pcstate.installed import InstalledProgram

WIN = "C:\\Windows"


def _sig(path: str, status: str | None = "Valid", exists: bool | None = True) -> Signature:
    return Signature(path, exists, status, "Microsoft Windows")


def _found(*items: Signature) -> dict[str, Signature]:
    return {s.path.lower(): s for s in items}


def test_healthy_system_has_no_findings() -> None:
    files = [f"{WIN}\\a.dll", f"{WIN}\\b.sys"]
    found = _found(*(_sig(f) for f in files))
    assert components.system_findings(files, found) == []
    assert components.driver_findings([{"name": "b", "path": files[1]}], found) == []


def test_missing_and_altered_system_files_are_critical() -> None:
    files = [f"{WIN}\\gone.dll", f"{WIN}\\changed.dll", f"{WIN}\\unsigned.dll"]
    found = _found(
        _sig(files[0], None, exists=False),
        _sig(files[1], "HashMismatch"),
        _sig(files[2], "NotSigned"),
    )
    missing, altered = components.system_findings(files, found)
    assert missing.severity is altered.severity is Severity.CRITICAL
    assert "gone.dll" in str(missing.evidence)
    assert "changed.dll" in str(altered.evidence) and "unsigned.dll" in str(altered.evidence)


def test_unreadable_signature_is_not_a_problem_nor_a_pass() -> None:
    s = _sig(f"{WIN}\\x.dll", "UnknownError")
    assert not components.has_problem(s) and components._not_judged(s)


def test_drivers_unsigned_are_a_warning() -> None:
    found = _found(_sig("C:\\d\\u.sys", "NotSigned"), _sig("C:\\d\\g.sys", None, exists=False))
    drivers = [
        {"name": "u", "path": "C:\\d\\u.sys"},
        {"name": "g", "path": "C:\\d\\g.sys"},
        {"name": "not read", "path": "C:\\d\\other.sys"},
    ]
    got = {f.id: f.severity for f in components.driver_findings(drivers, found)}
    assert got == {
        "integrity.drivers_unsigned": Severity.WARNING,
        "integrity.drivers_missing": Severity.WARNING,
    }


def test_files_this_user_may_not_see_are_not_missing() -> None:
    path = "C:\\ProgramData\\Protected\\p.sys"
    hidden = _sig(path, None, exists=None)
    drivers = [{"name": "p", "path": path, "running": True}]
    assert not components.has_problem(hidden) and components._not_judged(hidden)
    assert components.system_findings([path], _found(hidden)) == []
    assert components.driver_findings(drivers, _found(hidden)) == []
    # A running driver was loaded from somewhere: "not found" is our blind spot, not its absence.
    assert components.driver_findings(drivers, _found(_sig(path, None, exists=False))) == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows signatures")
def test_signatures_tell_present_and_missing_files_apart(tmp_path: Path) -> None:
    present, gone = tmp_path / "a.txt", tmp_path / "no" / "b.txt"
    present.touch()
    found, errors = signatures.read([str(present), str(gone)], tmp_path, tmp_path)
    assert errors == []
    assert found[str(present).lower()].exists is True
    assert found[str(gone).lower()].exists is False


@pytest.mark.parametrize(
    ("registered", "expected"),
    [
        ("\\??\\C:\\Program Files\\V\\n.sys", "C:\\Program Files\\V\\n.sys"),
        ("\\SystemRoot\\System32\\drivers\\a.sys", f"{WIN}\\System32\\drivers\\a.sys"),
        ("System32\\drivers\\a.sys", f"{WIN}\\System32\\drivers\\a.sys"),
        (f"{WIN}\\System32\\drivers\\a.sys", f"{WIN}\\System32\\drivers\\a.sys"),
    ],
)
def test_driver_paths_as_windows_registers_them(registered: str, expected: str) -> None:
    assert components.file_path(registered, WIN) == expected


def test_volumes() -> None:
    ok = {"letter": "C", "health": "Healthy", "status": "OK"}
    sick = {"letter": "D", "health": "Warning", "status": "Full Repair Needed"}
    unknown = {"letter": "E", "health": None}
    assert components.volume_findings([ok, unknown]) == []
    (found,) = components.volume_findings([ok, sick])
    assert "D: Warning" in str(found.evidence)


def test_windows_powershell_does_not_inherit_powershell_7_modules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PSModulePath", "C:\\Program Files\\PowerShell\\7\\Modules")
    assert not [k for k in windows_powershell_env() if k.upper() == "PSMODULEPATH"]


# --- libraries -------------------------------------------------------------------------------


def _program(*libraries_: str, is_64bit: bool = True) -> bytes:
    """A minimal program file with an import table."""
    pe, section_rva, section_raw = 0x40, 0x1000, 0x400
    optional_size = 240 if is_64bit else 224
    table = len(libraries_) * 20 + 20
    names, offsets = b"", []
    for name in libraries_:
        offsets.append(section_rva + table + len(names))
        names += name.encode() + b"\0"
    imports = b"".join(struct.pack("<IIIII", 1, 0, 0, o, 1) for o in offsets) + bytes(20) + names
    optional = bytearray(optional_size)
    struct.pack_into("<H", optional, 0, 0x20B if is_64bit else 0x10B)
    struct.pack_into("<II", optional, 120 if is_64bit else 104, section_rva, len(imports))
    coff = struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, optional_size, 0)
    section = b".idata\0\0" + struct.pack("<IIII", len(imports), section_rva, 512, section_raw)
    head = b"MZ" + bytes(58) + struct.pack("<I", pe) + b"PE\0\0" + coff + bytes(optional)
    return (head + section.ljust(40, b"\0")).ljust(section_raw, b"\0") + imports.ljust(512, b"\0")


@pytest.mark.parametrize("is_64bit", [True, False])
def test_imports_of_a_program(is_64bit: bool) -> None:
    got = pe_imports.parse(_program("KERNEL32.dll", "MSVCP140.dll", is_64bit=is_64bit))
    assert got == pe_imports.Imports(is_64bit, ("kernel32.dll", "msvcp140.dll"))


@pytest.mark.parametrize("data", [b"", b"MZ", b"not a program", _program("a.dll")[:0x410]])
def test_damaged_programs_are_an_error_not_a_crash(data: bytes, tmp_path: Path) -> None:
    file = tmp_path / "x.exe"
    file.write_bytes(data)
    with pytest.raises(pe_imports.PeError):
        pe_imports.read(file)


def test_missing_library_is_found_only_when_it_is_nowhere(tmp_path: Path) -> None:
    sys64, sys32 = tmp_path / "System32", tmp_path / "SysWOW64"
    app = tmp_path / "app"
    for folder in (sys64, sys32, app / "plugins"):
        folder.mkdir(parents=True)
    for name in ("kernel32.dll", "bthprops.cpl"):
        (sys64 / name).touch()
    (app / "plugins" / "own.dll").touch()
    system = libraries.System(sys64, sys32, (), ("x86_microsoft.vc90.crt_1fc8b3b9a1e18e3b",))
    exe = app / "app.exe"
    exe.write_bytes(
        _program("KERNEL32.dll", "api-ms-win-core-x-l1-1-0.dll", "own.dll", "msvcr90.dll",
                 "BTHPROPS", "gone.dll")
    )  # fmt: skip
    assert libraries.missing_libraries(exe, system) == ["gone.dll"]
    # A 32-bit program does not see the 64-bit folder.
    exe.write_bytes(_program("KERNEL32.dll", is_64bit=False))
    assert libraries.missing_libraries(exe, system) == ["kernel32.dll"]


def test_programs_that_cannot_be_judged_are_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "app.exe").write_bytes(_program("gone.dll"))
    program = InstalledProgram(
        **{f.name: None for f in dataclasses.fields(InstalledProgram)}
        | {"name": "Big", "location": str(tmp_path)}
    )
    system = libraries.System(tmp_path / "64", tmp_path / "32", (), ())
    assert libraries.check_programs([program], system, 1, 60).programs == 1
    monkeypatch.setattr(libraries, "MAX_PROGRAM_FILES", 0)
    got = libraries.check_programs([program], system, 1, 60)
    assert got.programs == 0 and got.broken == [] and len(got.errors) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="reads this PC's own programs")
def test_this_interpreter_has_all_its_libraries() -> None:
    assert (
        libraries.missing_libraries(Path(sys.base_prefix) / "python.exe", libraries.this_system())
        == []
    )


# --- full scan -------------------------------------------------------------------------------


def test_sfc_results_come_from_the_log_after_the_start() -> None:
    log = "\n".join(
        [
            "2026-12-13 10:00:00, Info                  CSI    00000001 [SR] Cannot repair member file old",
            "2026-12-13 12:00:01, Info                  CSI    00000002 [SR] Verifying 100 components",
            "2026-12-13 12:00:02, Info                  CSI    00000003 [SR] Cannot verify component files for x",
            "2026-12-13 12:00:03, Info                  CBS    something else",
            "2026-12-13 12:00:04, Info                  CSI    00000004 [SR] Verify complete",
        ]
    )
    lines, problems = system_scan.sfc_problems(log, datetime(2026, 12, 13, 12, 0, 0))
    assert lines == 3 and problems == ["Cannot verify component files for x"]


def test_changed_package_files() -> None:
    dpkg = (
        "??5?????? c /etc/ssh/sshd_config\n??5??????   /usr/bin/ls\nmissing     /usr/lib/libx.so\n"
    )
    got = system_scan.package_files(dpkg)
    assert got == system_scan.PackageFiles(["/usr/bin/ls", "/usr/lib/libx.so"], 1, [])
    rpm = "S.5....T.  c /etc/fstab\n.......T.    /usr/bin/ok\nS.5....T.    /usr/bin/cat\n"
    assert system_scan.package_files(rpm) == system_scan.PackageFiles(["/usr/bin/cat"], 1, [])
    assert system_scan.package_files("") == system_scan.PackageFiles([], 0, [])


def test_package_files_an_ordinary_user_may_not_read() -> None:
    output = (
        "missing     /etc/polkit-1/rules.d (Permission denied)\n"
        "missing   c /etc/sudoers.d/README (Permission denied)\n"
        "..?......    /usr/bin/sudo\n"
        "missing     /usr/share/doc/a (copy)\n"
    )
    got = system_scan.package_files(output)
    assert got.changed == ["/usr/share/doc/a (copy)"] and got.config == 0
    assert got.unreadable == ["/etc/polkit-1/rules.d", "/etc/sudoers.d/README", "/usr/bin/sudo"]
