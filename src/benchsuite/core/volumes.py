"""What is behind a volume: a disk of the PC, a network share, or no physical disk that the
system shows (the drive of a cloud service, a disk in memory, some encrypted containers).

The type and the file system prove nothing: Google Drive shows itself as a fixed FAT32 disk,
pCloud as a removable exFAT one, with the sizes they like. Windows is asked on which stretch of
which disk the volume lies; those drives answer "none" or do not know the question. Read-only
and instant, no administrator rights.

Assumptions: the volume is judged and not the folder, so a folder of a real disk that a cloud
program keeps in sync counts as on a disk. A cloud mounted as a network share is a network share.
Outside Windows only the file systems listed in the parameters are recognised: any other volume
the system calls internal or external counts as a disk, the rest is "unknown".
"""

from __future__ import annotations

import ctypes
import shutil
import struct
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import psutil

from benchsuite.core.drives import (
    DriveKind,
    ask_volume,
    descriptor_model,
    device_descriptor,
    drive_kind,
    existing_parent,
    is_share,
    windows_volume,
)
from benchsuite.parameters.core import (
    NETWORK_FILE_SYSTEMS,
    NO_DISK_FILE_SYSTEMS,
    WINDOWS_DRIVE_REMOTE,
    WINDOWS_ERROR_INVALID_FUNCTION,
    WINDOWS_ERROR_MORE_DATA,
    WINDOWS_EXTENT_FORMAT,
    WINDOWS_EXTENTS_OFFSET,
    WINDOWS_IOCTL_VOLUME_DISK_EXTENTS,
    WINDOWS_LABEL_CHARS,
)


class Backing(StrEnum):
    DISK = "disk"
    NETWORK = "network"
    NO_DISK = "no_disk"
    UNKNOWN = "unknown"  # the system did not answer


@dataclass(frozen=True)
class Volume:
    path: str  # "C:\\" or the mount point
    name: str  # given by the user or by the service; "" when there is none
    model: str  # of the disk; "" when not known
    size_bytes: int | None
    backing: Backing


def backing(path: Path) -> Backing:
    where = existing_parent(path)
    if sys.platform == "win32":
        return _windows(*windows_volume(where))
    by_name = _by_file_system(file_system(where))
    if by_name is not None:
        return by_name
    return Backing.UNKNOWN if drive_kind(where) is DriveKind.UNKNOWN else Backing.DISK


def _by_file_system(kind: str | None) -> Backing | None:
    if kind in NETWORK_FILE_SYSTEMS:
        return Backing.NETWORK
    return Backing.NO_DISK if kind in NO_DISK_FILE_SYSTEMS else None


def file_system(folder: Path) -> str | None:
    """Type of the file system a folder is on ("ext4", "tmpfs"); None when it is not listed."""
    here = folder.resolve()
    mounts = [
        p
        for p in psutil.disk_partitions(all=True)
        if here.is_relative_to(p.mountpoint) and p.fstype
    ]
    best = max(mounts, key=lambda p: len(p.mountpoint), default=None)
    return best.fstype if best is not None else None


def _windows(root: str, device: str) -> Backing:
    if sys.platform != "win32" or not root:
        return Backing.UNKNOWN
    if is_share(root) or ctypes.WinDLL("kernel32").GetDriveTypeW(root) == WINDOWS_DRIVE_REMOTE:
        return Backing.NETWORK
    return extents_backing(*ask_volume(device, WINDOWS_IOCTL_VOLUME_DISK_EXTENTS))


def extents_backing(answer: bytes | None, error: int) -> Backing:
    """From a VOLUME_DISK_EXTENTS (None and the system's error code when it was refused)."""
    if answer is None:
        if error == WINDOWS_ERROR_MORE_DATA:  # on more disks than the answer has room for
            return Backing.DISK
        # The driver of the volume does not know the question: it manages no disk.
        return Backing.NO_DISK if error == WINDOWS_ERROR_INVALID_FUNCTION else Backing.UNKNOWN
    size = struct.calcsize(WINDOWS_EXTENT_FORMAT)
    if len(answer) < WINDOWS_EXTENTS_OFFSET + size:
        return Backing.UNKNOWN
    (count,) = struct.unpack_from("<I", answer)
    body = answer[WINDOWS_EXTENTS_OFFSET : WINDOWS_EXTENTS_OFFSET + count * size]
    whole = body[: len(body) // size * size]
    lengths = [length for _disk, _start, length in struct.iter_unpack(WINDOWS_EXTENT_FORMAT, whole)]
    return Backing.DISK if any(lengths) else Backing.NO_DISK


def volume_name(path: Path) -> str:
    """The label of the Windows volume a path is on; "" elsewhere, without one or when it cannot be read."""
    if sys.platform != "win32":
        return ""
    label = ctypes.create_unicode_buffer(WINDOWS_LABEL_CHARS)
    kernel = ctypes.WinDLL("kernel32")
    ok = kernel.GetVolumeInformationW(
        windows_volume(path)[0], label, len(label), None, None, None, None, 0
    )
    return label.value if ok else ""


def mounted() -> list[Volume]:
    """The volumes files can be written to (optical and read-only ones left out)."""
    return [_volume(path) for path in _writable()]


def writable_paths() -> list[str]:
    """Where the volumes that are not cloud or virtual drives are, without asking their details."""
    return [path for path in _writable() if backing(Path(path)) is not Backing.NO_DISK]


def _writable() -> list[str]:
    found = psutil.disk_partitions(all=False)
    return [p.mountpoint for p in found if p.fstype and "ro" not in p.opts.split(",")]


def _volume(path: str) -> Volume:
    kind = backing(Path(path))
    if kind is Backing.NETWORK:  # a server that is off would make every question wait
        return Volume(path, "", "", None, kind)
    try:
        size: int | None = shutil.disk_usage(path).total
    except OSError:
        size = None
    model = ""
    if kind is Backing.DISK:
        model = descriptor_model(device_descriptor(windows_volume(Path(path))[1]))
    return Volume(path, volume_name(Path(path)), model, size, kind)
