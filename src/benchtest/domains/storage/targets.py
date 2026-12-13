"""Storage targets: which volumes/folders to test, free-space checks and scratch folders.

`Options.drives` holds drive letters ("C", "D:") or folders. With none, the target is the
system drive on Windows and the volume of `.bench` elsewhere. Test files always go in a
dedicated scratch folder that is removed afterwards, even when the benchmark fails.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from benchtest.core import proc
from benchtest.core.context import Context
from benchtest.core.files import remove_tree
from benchtest.core.i18n import T, Text, UserText
from benchtest.core.model import BenchSkipped
from benchtest.core.paths import safe_name
from benchtest.parameters.storage import (
    FREE_MARGIN_BYTES,
    FREE_MARGIN_PCT,
    GB,
    SCRATCH_DIR_NAME,
    VOLUME_INFO_TIMEOUT_S,
)

R = TypeVar("R")

_DRIVE = re.compile(r"^([A-Za-z]):?[\\/]?$")


@dataclass(frozen=True)
class Target:
    label: str  # shown to the user: "C:" or the folder
    prefix: str  # metric key prefix: "" for the default target, else "<slug>_"
    base: Path  # folder inside which the scratch folder is created
    drive_letter: str  # "C" on Windows drive targets, "" otherwise


@dataclass(frozen=True)
class Space:
    total: int
    free: int

    @property
    def usable(self) -> int:
        """Bytes a test may write while leaving the safety margin free."""
        margin = max(FREE_MARGIN_BYTES, int(self.total * FREE_MARGIN_PCT / 100))
        return max(0, self.free - margin)


def resolve(ctx: Context) -> list[Target]:
    """The targets of this run; raises BenchSkipped when none of them exists."""
    if not ctx.options.drives:
        return [_default(ctx)]
    targets: list[Target] = []
    missing: list[str] = []
    default = _default(ctx)
    for raw in ctx.options.drives:
        target = _from_option(ctx, raw, default)
        if target is None:
            missing.append(raw)
        else:
            targets.append(target)
    if missing:
        ctx.progress(T("storage.target.progress.missing", targets=missing))
    if not targets:
        raise BenchSkipped(T("storage.target.skip.none_valid", targets=list(ctx.options.drives)))
    return targets


def _system_letter() -> str:
    return os.environ.get("SYSTEMDRIVE", "C:").rstrip(":\\/")[:1].upper()


def _default(ctx: Context) -> Target:
    if ctx.platform.os == "windows":
        letter = _system_letter()
        return _drive_target(ctx, letter, default=True)
    return Target(label=str(ctx.paths.root), prefix="", base=ctx.work_dir, drive_letter="")


def _drive_target(ctx: Context, letter: str, *, default: bool) -> Target:
    root = Path(f"{letter}:\\")
    bench_drive = ctx.paths.root.resolve().drive.rstrip(":").upper()
    base = ctx.work_dir if bench_drive == letter else root
    prefix = "" if default else f"{letter.lower()}_"
    return Target(label=f"{letter}:", prefix=prefix, base=base, drive_letter=letter)


def _from_option(ctx: Context, raw: str, default: Target) -> Target | None:
    match = _DRIVE.match(raw.strip())
    if ctx.platform.os == "windows" and match:
        letter = match.group(1).upper()
        if not Path(f"{letter}:\\").exists():
            return None
        return _drive_target(ctx, letter, default=letter == default.drive_letter)
    folder = Path(raw).expanduser()
    if not folder.is_dir():
        return None
    slug = safe_name(str(folder.resolve())).lower().replace("-", "_").replace(".", "_")
    return Target(label=str(folder), prefix=f"{slug}_", base=folder, drive_letter="")


def space(target: Target) -> Space:
    usage = shutil.disk_usage(target.base)
    return Space(total=usage.total, free=usage.free)


def require_space(target: Target, needed_bytes: int) -> Space:
    """Raise BenchSkipped when writing `needed_bytes` would eat into the safety margin."""
    sp = space(target)
    if sp.usable < needed_bytes:
        raise BenchSkipped(
            T(
                "storage.target.skip.no_space",
                target=target.label,
                free_gb=sp.free / GB,
                needed_gb=needed_bytes / GB,
            )
        )
    return sp


@contextmanager
def scratch(ctx: Context, target: Target, bench_name: str) -> Iterator[Path]:
    """A fresh folder on the target, removed afterwards even on error."""
    folder = target.base / f"{SCRATCH_DIR_NAME}-{bench_name}"
    remove_tree(folder)
    folder.mkdir(parents=True)
    try:
        yield folder
    finally:
        try:
            remove_tree(folder)
        except OSError as exc:
            ctx.log.warning("cannot remove scratch folder %s: %s", folder, exc)
        if folder.exists():
            ctx.log.warning("cannot remove scratch folder %s", folder)
            ctx.progress(T("storage.target.progress.scratch_left", folder=str(folder)))


def volume_info(ctx: Context, target: Target) -> dict[str, Any]:
    """Facts about the target volume (file system, size; disk model and bus on Windows)."""
    sp = space(target)
    info: dict[str, Any] = {
        "target": target.label,
        "total_gb": round(sp.total / GB, 1),
        "free_gb": round(sp.free / GB, 1),
    }
    if target.drive_letter and ctx.platform.os == "windows":
        info.update(_windows_disk(target.drive_letter))
    return info


def _windows_disk(letter: str) -> dict[str, Any]:
    if not _DRIVE.match(letter):
        raise ValueError(f"invalid drive letter {letter!r}")
    script = (
        f"$p = Get-Partition -DriveLetter {letter} -ErrorAction Stop; "
        "$d = Get-Disk -Number $p.DiskNumber -ErrorAction Stop; "
        f"$v = Get-Volume -DriveLetter {letter} -ErrorAction Stop; "
        "[ordered]@{disk_model=$d.FriendlyName; bus_type=[string]$d.BusType; "
        "file_system=$v.FileSystem} | ConvertTo-Json -Compress"
    )
    try:
        result = proc.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            timeout_s=VOLUME_INFO_TIMEOUT_S,
        )
    except proc.ProcessError as exc:
        return {"disk_info_error": str(exc)}
    try:
        data: dict[str, Any] = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return {"disk_info_error": f"invalid JSON from Get-Disk: {exc}"}
    return data


def skip_reason(exc: BenchSkipped) -> UserText:
    """The (translatable) reason a BenchSkipped carries."""
    first = exc.args[0] if exc.args else ""
    return first if isinstance(first, str | Text) else str(first)


def run_each(ctx: Context, measure: Callable[[Target], R]) -> tuple[list[R], list[UserText]]:
    """Run `measure` on every target. A target without enough space is skipped (reason kept);
    when every target is skipped the benchmark is skipped."""
    done: list[R] = []
    skipped: list[UserText] = []
    for target in resolve(ctx):
        try:
            done.append(measure(target))
        except BenchSkipped as exc:
            reason = skip_reason(exc)
            ctx.progress(T("storage.target.progress.skipped", target=target.label, reason=reason))
            skipped.append(reason)
    if not done:
        raise BenchSkipped(T("storage.target.skip.all", reasons=skipped))
    return done, skipped
