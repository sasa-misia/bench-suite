"""Is a folder on an internal disk, on an external one (USB, SD, network), or unknown?

Read-only OS queries, no administrator rights. A Thunderbolt NVMe enclosure reports itself as a
plain NVMe disk, so it counts as internal.
"""

from __future__ import annotations

import ctypes
import os
import plistlib
import re
import struct
import subprocess
import sys
from enum import StrEnum
from pathlib import Path

from benchsuite.parameters.core import (
    DRIVE_QUERY_TIMEOUT_S,
    WINDOWS_BUS_TYPE_OFFSET,
    WINDOWS_DESCRIPTOR_BYTES,
    WINDOWS_DRIVE_TYPES_EXTERNAL,
    WINDOWS_EXTERNAL_BUS_TYPES,
    WINDOWS_IOCTL_STORAGE_QUERY_PROPERTY,
    WINDOWS_OPEN_EXISTING,
)


class DriveKind(StrEnum):
    INTERNAL = "internal"
    EXTERNAL = "external"
    UNKNOWN = "unknown"


def existing_parent(path: Path) -> Path:
    """The path itself or its closest existing ancestor (the folder may not exist yet)."""
    resolved = path.resolve()
    return next((p for p in (resolved, *resolved.parents) if p.exists()), resolved)


def drive_kind(path: Path) -> DriveKind:
    where = existing_parent(path)
    if sys.platform == "win32":
        return _windows(where)
    if sys.platform == "darwin":
        return _macos(where)
    return _linux(where)


def _windows(path: Path) -> DriveKind:
    if sys.platform != "win32":
        return DriveKind.UNKNOWN
    drive = path.drive
    if drive.startswith("\\\\"):  # UNC: a network share
        return DriveKind.EXTERNAL
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if kernel.GetDriveTypeW(drive + "\\") in WINDOWS_DRIVE_TYPES_EXTERNAL:
        return DriveKind.EXTERNAL
    kernel.CreateFileW.restype = ctypes.c_void_p
    share_read_write = 1 | 2
    handle = kernel.CreateFileW(
        f"\\\\.\\{drive}", 0, share_read_write, None, WINDOWS_OPEN_EXISTING, 0, None
    )
    if handle is None or handle == ctypes.c_void_p(-1).value:
        return DriveKind.UNKNOWN
    try:
        query = struct.pack("<III", 0, 0, 0)  # StorageDeviceProperty, PropertyStandardQuery
        buffer = ctypes.create_string_buffer(WINDOWS_DESCRIPTOR_BYTES)
        returned = ctypes.c_ulong(0)
        ok = kernel.DeviceIoControl(
            ctypes.c_void_p(handle),
            WINDOWS_IOCTL_STORAGE_QUERY_PROPERTY,
            query,
            len(query),
            buffer,
            len(buffer),
            ctypes.byref(returned),
            None,
        )
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))
    return bus_kind(buffer.raw[: returned.value]) if ok else DriveKind.UNKNOWN


def bus_kind(descriptor: bytes) -> DriveKind:
    """Kind from a STORAGE_DEVICE_DESCRIPTOR (its BusType field)."""
    if len(descriptor) < WINDOWS_BUS_TYPE_OFFSET + struct.calcsize("<I"):
        return DriveKind.UNKNOWN
    (bus,) = struct.unpack_from("<I", descriptor, WINDOWS_BUS_TYPE_OFFSET)
    if bus == 0:  # BusTypeUnknown
        return DriveKind.UNKNOWN
    return DriveKind.EXTERNAL if bus in WINDOWS_EXTERNAL_BUS_TYPES else DriveKind.INTERNAL


def _linux(path: Path) -> DriveKind:
    if sys.platform == "win32":
        return DriveKind.UNKNOWN
    device = os.stat(path).st_dev
    link = Path(f"/sys/dev/block/{os.major(device)}:{os.minor(device)}")
    if not link.exists():  # overlay, network and some btrfs volumes have no block device
        return DriveKind.UNKNOWN
    return sysfs_kind(str(link.resolve()), _removable(link.resolve()))


def _removable(block: Path) -> bool:
    for folder in (block, block.parent):  # a partition keeps the flag on its parent disk
        flag = folder / "removable"
        if flag.is_file():
            return flag.read_text(encoding="ascii").strip() == "1"
    return False


def sysfs_kind(sysfs_path: str, removable: bool) -> DriveKind:
    if removable or re.search(r"/usb\d+/", sysfs_path):
        return DriveKind.EXTERNAL
    return DriveKind.UNKNOWN if "/virtual/" in sysfs_path else DriveKind.INTERNAL


def _macos(path: Path) -> DriveKind:
    try:
        mount = next(p for p in (path, *path.parents) if os.path.ismount(p))
        out = subprocess.run(
            ["/usr/sbin/diskutil", "info", "-plist", str(mount)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=DRIVE_QUERY_TIMEOUT_S,
            check=True,
        ).stdout
        internal = plistlib.loads(out).get("Internal")
    except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException):
        return DriveKind.UNKNOWN
    if internal is None:
        return DriveKind.UNKNOWN
    return DriveKind.INTERNAL if internal else DriveKind.EXTERNAL
