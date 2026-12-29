"""What is behind a volume: answers recorded on Windows 11 (2026-12-29), nothing is written."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from benchsuite.core import volumes
from benchsuite.core.drives import descriptor_model, is_share, windows_volume
from benchsuite.core.volumes import Backing, extents_backing

# IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS of an NVMe partition and of Google Drive (File Stream).
NVME = "0100000000000000000000000000000000005011000000000000507698000000"
GOOGLE_DRIVE = "0100000000000000000000000000000000000000000000000000000000000000"
PCLOUD_ERROR = 1  # ERROR_INVALID_FUNCTION
ACCESS_DENIED = 5


def test_recorded_answers() -> None:
    assert extents_backing(bytes.fromhex(NVME), 0) is Backing.DISK
    assert extents_backing(bytes.fromhex(GOOGLE_DRIVE), 0) is Backing.NO_DISK
    assert extents_backing(None, PCLOUD_ERROR) is Backing.NO_DISK


def test_no_answer_is_not_known_and_never_a_cloud_drive() -> None:
    assert extents_backing(None, ACCESS_DENIED) is Backing.UNKNOWN
    assert extents_backing(b"\x01\x00\x00\x00", 0) is Backing.UNKNOWN


def test_a_volume_on_several_disks_is_on_a_disk() -> None:
    more_data = 234
    assert extents_backing(None, more_data) is Backing.DISK
    two = bytes.fromhex("02" + NVME[2:] + NVME[16:])
    assert extents_backing(two, 0) is Backing.DISK


def test_the_model_comes_from_the_descriptor_of_the_disk() -> None:
    head = bytearray(57)
    head[16] = 57  # ProductIdOffset
    assert descriptor_model(bytes(head) + b"SAMSUNG MZAL41T0HBLB-00BL2  \0rest") == (
        "SAMSUNG MZAL41T0HBLB-00BL2"
    )
    assert descriptor_model(bytes(57)) == "" and descriptor_model(b"") == ""


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("nfs4", Backing.NETWORK), ("fuse.rclone", Backing.NO_DISK), ("ext4", None), (None, None)],
)
def test_file_systems_outside_windows(kind: str | None, expected: Backing | None) -> None:
    assert volumes._by_file_system(kind) is expected


def test_the_volume_of_this_folder_is_listed_with_its_size(tmp_path: Path) -> None:
    assert volumes.backing(tmp_path / "not" / "yet") is volumes.backing(tmp_path)
    if sys.platform == "win32":  # elsewhere a container may list no volume at all
        mine = [v for v in volumes.mounted() if v.path == tmp_path.resolve().anchor]
        assert len(mine) == 1 and mine[0].size_bytes
        assert mine[0].backing is volumes.backing(tmp_path)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows volumes")
def test_a_volume_mounted_in_a_folder_is_judged_and_not_the_letter_above(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    device = "\\\\?\\Volume{cloud}"
    asked: list[str] = []

    def answer(name: str, _question: int, _query: bytes = b"") -> tuple[bytes, int]:
        asked.append(name)
        return bytes.fromhex(GOOGLE_DRIVE), 0

    monkeypatch.setattr(volumes, "windows_volume", lambda p: (f"{p}\\", device))
    monkeypatch.setattr(volumes, "ask_volume", answer)
    assert volumes.backing(tmp_path) is Backing.NO_DISK and asked == [device]
    listed = volumes._volume(str(tmp_path))
    assert (listed.backing, listed.model) == (Backing.NO_DISK, "")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows volumes")
def test_a_letter_and_a_share_are_told_apart(tmp_path: Path) -> None:
    root, device = windows_volume(tmp_path)
    assert device == "\\\\.\\" + root.rstrip("\\")
    assert is_share("\\\\server\\share\\") and not is_share("\\\\?\\Volume{x}\\")
