"""The tool leaves nothing behind: temporary space, external drives, crashes, cleaning."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

import pytest

from benchsuite.core import footprint
from benchsuite.core.drives import DriveKind, bus_kind, drive_kind, sysfs_kind
from benchsuite.core.i18n import render
from benchsuite.core.paths import OUTSIDE_PREFIX, BenchPaths
from benchsuite.core.volumes import Backing
from benchsuite.domains.pcstate.common import expand

DEAD_PID = 2**22 + 1  # above the PID range of every supported system


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> BenchPaths:
    internal = tmp_path / "internal"
    internal.mkdir()
    monkeypatch.setattr(footprint, "user_temp_base", lambda: internal)
    monkeypatch.setattr(footprint, "backing", lambda _p: Backing.DISK)
    return BenchPaths(tmp_path / "stick" / ".bench")


def _external_home(monkeypatch: pytest.MonkeyPatch, paths: BenchPaths) -> None:
    def kind(path: Path) -> DriveKind:
        return DriveKind.EXTERNAL if path == paths.root else DriveKind.INTERNAL

    monkeypatch.setattr(footprint, "drive_kind", kind)


def _never(folder: Path, error: str) -> None:
    pytest.fail(f"left behind: {folder} ({error})")


def test_internal_run_keeps_everything_in_bench(
    paths: BenchPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(footprint, "drive_kind", lambda _p: DriveKind.INTERNAL)
    monkeypatch.delenv(footprint.ENV_USER_TEMP, raising=False)  # the launcher sets it
    before = tempfile.gettempdir()
    location = footprint.locate(paths)
    assert not location.relocated and not footprint.notice(location)
    with footprint.session(paths, location, _never) as inner:
        assert inner.work.is_relative_to(paths.root)
        assert Path(tempfile.gettempdir()).is_relative_to(paths.temp)  # tools' own files too
        assert (paths.temp / "README.txt").is_file()
        # `pcstate` still inspects the user's real folder, not ours.
        assert expand("%TEMP%") == os.environ[footprint.ENV_USER_TEMP] == before
    assert not paths.temp.exists() and tempfile.gettempdir() == before


def test_the_users_temporary_folder_kept_by_the_launcher_wins(
    paths: BenchPaths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The launcher already moved TEMP into `.bench`: that is not the folder to inspect."""
    monkeypatch.setattr(footprint, "drive_kind", lambda _p: DriveKind.INTERNAL)
    monkeypatch.setenv(footprint.ENV_USER_TEMP, str(tmp_path))
    with footprint.session(paths, footprint.locate(paths), _never):
        assert expand("%TEMP%") == str(tmp_path)
    assert os.environ[footprint.ENV_USER_TEMP] == str(tmp_path)


def test_programs_opened_for_the_user_get_their_own_temporary_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The browser that shows a report outlives the command: it must not write into `.bench`."""
    monkeypatch.setenv(footprint.ENV_USER_TEMP, "the-users-own")
    monkeypatch.setenv("TEMP", "ours")
    monkeypatch.setenv("TMPDIR", "ours")
    monkeypatch.delenv("TMP", raising=False)
    seen: list[dict[str, str | None]] = []
    monkeypatch.setattr(
        webbrowser,
        "open",
        lambda _u: seen.append({k: os.environ.get(k) for k in footprint.ENV_TEMP}),
    )
    footprint.open_for_user(tmp_path / "report.html")
    assert seen == [{"TEMP": "the-users-own", "TMP": None, "TMPDIR": "the-users-own"}]
    assert os.environ["TEMP"] == "ours" and "TMP" not in os.environ


def test_clean_empties_the_launchers_folder_but_keeps_the_locks_uv_is_using(
    paths: BenchPaths,
) -> None:
    paths.launcher_temp.mkdir(parents=True)
    lock, junk = paths.launcher_temp / "uv-1.lock", paths.launcher_temp / "left.tmp"
    lock.touch()
    junk.write_bytes(b"x")
    (cleaned,) = footprint.clean(paths)
    assert (cleaned.folder, cleaned.size_bytes, cleaned.error) == (junk, 1, "")
    assert lock.exists() and not junk.exists()


def test_external_drive_works_on_the_internal_disk_and_says_so(
    paths: BenchPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    _external_home(monkeypatch, paths)
    location = footprint.locate(paths)
    assert location.relocated
    (text,) = footprint.notice(location)
    assert str(location.temp) in str(text) and str(paths.root) in str(text)
    with footprint.session(paths, location, _never) as inner:
        assert inner.results == paths.results  # results stay with the tool
        assert not inner.work.is_relative_to(paths.root)
        assert footprint.outside_folders(paths) == [location.temp]
    assert not location.temp.exists() and not footprint.outside_folders(paths)


def test_system_that_itself_runs_from_an_external_disk_stays_in_bench(
    paths: BenchPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(footprint, "drive_kind", lambda _p: DriveKind.EXTERNAL)
    location = footprint.locate(paths)
    assert not location.relocated and footprint.notice(location)


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_nothing_is_left_after_a_failure(
    paths: BenchPaths, monkeypatch: pytest.MonkeyPatch, error: type[BaseException]
) -> None:
    _external_home(monkeypatch, paths)
    location = footprint.locate(paths)
    with pytest.raises(error), footprint.session(paths, location, _never) as inner:
        inner.work.mkdir(parents=True)
        (inner.work / "big.dat").write_bytes(b"x")
        raise error
    assert not location.temp.exists()


def test_a_folder_that_cannot_be_removed_is_reported_and_remembered(
    paths: BenchPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    _external_home(monkeypatch, paths)
    location = footprint.locate(paths)
    left: list[Path] = []
    real = footprint.remove_tree

    def locked(folder: Path) -> None:
        if folder.exists():
            raise PermissionError("in use")

    with footprint.session(paths, location, lambda f, _e: left.append(f)):
        monkeypatch.setattr(footprint, "remove_tree", locked)
    assert left == [location.temp] and footprint.outside_folders(paths) == [location.temp]
    monkeypatch.setattr(footprint, "remove_tree", real)
    assert [c.folder for c in footprint.clean(paths)] == [location.temp]
    assert not location.temp.exists() and not footprint.outside_folders(paths)


CRASH = """
import os, sys
from pathlib import Path
from benchsuite.core import footprint
from benchsuite.core.paths import BenchPaths
paths = BenchPaths(Path(sys.argv[1]))
location = footprint.locate(paths, sys.argv[2])
with footprint.session(paths, location, print) as inner:
    inner.work.mkdir(parents=True)
    (inner.work / "big.dat").write_bytes(b"x" * 1000)
    os._exit(9)  # like a power cut: no cleanup code runs
"""


def test_the_next_run_removes_what_a_crash_left(paths: BenchPaths, tmp_path: Path) -> None:
    elsewhere = tmp_path / "other-disk"
    elsewhere.mkdir()
    done = subprocess.run(
        [sys.executable, "-c", CRASH, str(paths.root), str(elsewhere)], check=False
    )
    assert done.returncode == 9
    (leftover,) = list(elsewhere.iterdir())
    assert leftover.name.startswith(OUTSIDE_PREFIX)
    (cleaned,) = footprint.clean(paths)
    assert cleaned.folder == leftover and cleaned.size_bytes >= 1000 and not cleaned.error
    assert not list(elsewhere.iterdir())


def test_clean_never_touches_results_or_folders_that_are_not_ours(paths: BenchPaths) -> None:
    precious = paths.root.parent / "holiday-photos"
    for folder in (precious, paths.results, paths.temp):
        folder.mkdir(parents=True)
    journal = paths.root / "temp-locations.json"
    journal.write_text(json.dumps([str(precious), str(paths.results), 3]), encoding="utf-8")
    assert [c.folder for c in footprint.clean(paths)] == [paths.temp]
    assert precious.is_dir() and paths.results.is_dir()
    with pytest.raises(ValueError):
        footprint.record_outside(paths, precious)


def test_folders_of_another_running_copy_are_not_touched(paths: BenchPaths) -> None:
    base = footprint.user_temp_base()
    running = base / f"{OUTSIDE_PREFIX}-{os.getpid()}"
    abandoned = base / f"{OUTSIDE_PREFIX}-{DEAD_PID}"
    running.mkdir()
    abandoned.mkdir()
    assert footprint.leftovers(paths) == [abandoned]


def test_bus_type_of_a_windows_disk() -> None:
    def descriptor(bus: int) -> bytes:
        return bytes(28) + struct.pack("<I", bus) + bytes(8)

    assert bus_kind(descriptor(7)) is DriveKind.EXTERNAL  # USB
    assert bus_kind(descriptor(17)) is DriveKind.INTERNAL  # NVMe
    assert bus_kind(descriptor(0)) is DriveKind.UNKNOWN
    assert bus_kind(b"") is DriveKind.UNKNOWN


def test_a_cloud_drive_is_told_and_keeps_no_temporary_files(
    paths: BenchPaths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cloud = tmp_path / "stick"
    monkeypatch.setattr(footprint, "drive_kind", lambda _p: DriveKind.UNKNOWN)
    monkeypatch.setattr(
        footprint,
        "backing",
        lambda p: Backing.NO_DISK if p.is_relative_to(cloud) else Backing.DISK,
    )
    location = footprint.locate(paths)
    assert location.relocated and location.temp.is_relative_to(tmp_path / "internal")
    assert str(paths.root) in render(footprint.notice(location)[0])
    assert str(location.temp) in render(footprint.notice(location)[1])
    chosen = footprint.locate(paths, str(cloud / "temp"))
    assert len(footprint.notice(chosen)) == 2
    assert "no_disk" not in location.as_dict()  # the results format does not change


def test_linux_block_devices() -> None:
    usb = "/sys/devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host0/block/sda/sda1"
    nvme = "/sys/devices/pci0000:00/0000:00:1d.0/nvme/nvme0/nvme0n1/nvme0n1p2"
    assert sysfs_kind(usb, removable=False) is DriveKind.EXTERNAL
    assert sysfs_kind(nvme, removable=False) is DriveKind.INTERNAL
    assert sysfs_kind("/sys/devices/virtual/block/dm-0", removable=False) is DriveKind.UNKNOWN


def test_a_missing_folder_is_judged_by_its_parent(tmp_path: Path) -> None:
    assert drive_kind(tmp_path / "not" / "yet") == drive_kind(tmp_path)
