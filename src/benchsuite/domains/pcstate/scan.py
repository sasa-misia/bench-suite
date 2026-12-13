"""Bounded, read-only folder size walker: entry and time caps, unreadable folders counted.

A capped walk is a lower bound (`complete=False`), never presented as the full size. Symbolic
links and junctions are not followed (their target is counted where it really lives, once).
Cloud placeholders (OneDrive "online-only" files) take no local space: they are counted apart.
"""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from benchsuite.core.i18n import T, Text, UserText
from benchsuite.domains.pcstate.common import joined
from benchsuite.parameters.pcstate import (
    FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS,
    FILE_ATTRIBUTE_RECALL_ON_OPEN,
    SCAN_CLOCK_CHECK_EVERY,
)

FileVisitor = Callable[[str, os.stat_result], None]
CAP_ENTRIES = "entries"
CAP_TIME = "time"
_CLOUD_ONLY = (
    stat.FILE_ATTRIBUTE_OFFLINE
    | FILE_ATTRIBUTE_RECALL_ON_OPEN
    | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)


@dataclass(frozen=True)
class Limits:
    max_entries: int
    max_seconds: float
    max_depth: int | None = None  # None = unlimited; 0 = only the root's own files


@dataclass(frozen=True)
class SizeResult:
    path: str
    exists: bool
    bytes: int = 0
    files: int = 0
    unreadable_dirs: int = 0
    first_error: str = ""
    complete: bool = True  # False: a cap stopped the walk or a root was unreadable
    cap: str = ""  # which cap stopped the walk: CAP_ENTRIES or CAP_TIME
    root_readable: bool = True  # False: a root could not be listed, its size is unknown
    cloud_only_files: int = 0

    def plus(self, other: SizeResult) -> SizeResult:
        return replace(
            self,
            exists=self.exists or other.exists,
            bytes=self.bytes + other.bytes,
            files=self.files + other.files,
            unreadable_dirs=self.unreadable_dirs + other.unreadable_dirs,
            first_error=self.first_error or other.first_error,
            complete=self.complete and other.complete,
            cap=self.cap or other.cap,
            root_readable=self.root_readable and other.root_readable,
            cloud_only_files=self.cloud_only_files + other.cloud_only_files,
        )

    @property
    def known(self) -> bool:
        """True when at least part of the size was measured (or nothing exists: 0 is real)."""
        return not self.exists or self.root_readable or self.bytes > 0

    @property
    def lower_bound(self) -> bool:
        return not self.complete or not self.root_readable or self.unreadable_dirs > 0


def _skip_dir(entry: os.DirEntry[str], st: os.stat_result) -> bool:
    """Symlinks and junctions (mount points); cloud-synced folders are reparse points too and
    are walked."""
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, "is_junction", None)  # Python >= 3.12
    if is_junction is not None:
        return bool(is_junction())
    return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


@dataclass
class _Walk:
    """Mutable accumulator local to one walk_size call."""

    limits: Limits
    deadline: float
    clock: Callable[[], float]
    on_file: FileVisitor | None
    total: int = 0
    files: int = 0
    unreadable: int = 0
    entries: int = 0
    cloud: int = 0
    first_error: str = ""
    cap: str = ""

    def error(self, where: str, exc: OSError) -> None:
        self.unreadable += 1
        self.first_error = self.first_error or f"{where}: {exc}"

    def over_cap(self) -> bool:
        self.entries += 1
        if self.entries > self.limits.max_entries:
            self.cap = CAP_ENTRIES
        elif self.entries % SCAN_CLOCK_CHECK_EVERY == 0 and self.clock() > self.deadline:
            self.cap = CAP_TIME
        return bool(self.cap)

    def folder(self, folder: str, depth: int, stack: list[tuple[str, int]]) -> None:
        """List one folder; raises OSError when the folder itself cannot be listed."""
        with os.scandir(folder) as it:
            for entry in it:
                if self.over_cap():
                    return
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError as exc:
                    self.error(entry.path, exc)
                    continue
                if stat.S_ISDIR(st.st_mode):
                    deeper = self.limits.max_depth is None or depth < self.limits.max_depth
                    if deeper and not _skip_dir(entry, st):
                        stack.append((entry.path, depth + 1))
                    continue
                if entry.is_symlink():
                    continue
                if getattr(st, "st_file_attributes", 0) & _CLOUD_ONLY:
                    self.cloud += 1
                    continue
                self.total += st.st_size
                self.files += 1
                if self.on_file is not None:
                    self.on_file(entry.path, st)


def _stat_root(root: str) -> os.stat_result:
    """os.stat, falling back to the parent's directory listing for files locked by Windows
    (pagefile.sys, hiberfil.sys: the listing has their size, opening them is denied)."""
    try:
        return os.stat(root)
    except PermissionError:
        parent, name = os.path.split(root)
        with os.scandir(parent) as it:
            for entry in it:
                if entry.name.lower() == name.lower():
                    return entry.stat(follow_symlinks=False)
        raise


def walk_size(
    root: str,
    limits: Limits,
    on_file: FileVisitor | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> SizeResult:
    """Sum the logical size of the files under `root` (or of `root` if it is a file)."""
    try:
        st_root = _stat_root(root)
    except FileNotFoundError:
        return SizeResult(root, exists=False)
    except OSError as exc:
        return SizeResult(
            root, True, unreadable_dirs=1, first_error=f"{root}: {exc}", root_readable=False
        )
    if not stat.S_ISDIR(st_root.st_mode):
        return SizeResult(root, exists=True, bytes=st_root.st_size, files=1)
    w = _Walk(limits, clock() + limits.max_seconds, clock, on_file)
    stack: list[tuple[str, int]] = [(root, 0)]
    while stack and not w.cap:
        folder, depth = stack.pop()
        try:
            w.folder(folder, depth, stack)
        except OSError as exc:
            w.error(folder, exc)
            if folder == root:
                return SizeResult(root, True, 0, 0, 1, w.first_error, root_readable=False)
    return SizeResult(
        root,
        True,
        w.total,
        w.files,
        w.unreadable,
        w.first_error,
        complete=not w.cap,
        cap=w.cap,
        cloud_only_files=w.cloud,
    )


def measure_paths(
    paths: Sequence[str], limits: Limits, clock: Callable[[], float] = time.monotonic
) -> SizeResult:
    """Several roots sharing one budget of entries and time (one category)."""
    total = SizeResult(", ".join(paths), exists=False)
    deadline = clock() + limits.max_seconds
    entries_left = limits.max_entries
    for path in paths:
        left = deadline - clock()
        if left <= 0 or entries_left <= 0:
            return replace(total, complete=False, cap=CAP_TIME if left <= 0 else CAP_ENTRIES)
        part = walk_size(
            path, replace(limits, max_seconds=left, max_entries=entries_left), None, clock
        )
        entries_left -= part.files + part.unreadable_dirs
        total = total.plus(part)
    return total


def describe(result: SizeResult) -> UserText:
    """Note for a size ("" when complete): partial scans and unreadable folders are always said."""
    parts: list[Text] = []
    if not result.complete:
        cap = (
            T("pcstate.scan.cap.time") if result.cap == CAP_TIME else T("pcstate.scan.cap.entries")
        )
        parts.append(T("pcstate.scan.partial", cap=cap))
    if not result.root_readable:
        parts.append(T("pcstate.scan.root_unreadable"))
    if result.unreadable_dirs:
        parts.append(T("pcstate.scan.unreadable", count=result.unreadable_dirs))
    if result.cloud_only_files:
        parts.append(T("pcstate.scan.cloud_only", count=result.cloud_only_files))
    return joined(parts)
