"""Keeps the machine clean: every temporary file goes to one clearly named, deletable folder.

- Normally `.bench/temp-safe-to-delete/`. TEMP/TMP/TMPDIR point there during a run, so the
  tools' own temporary files land there too.
- When `.bench` is on an external drive (USB stick, SD card, network) or on a cloud drive,
  working there would measure that drive instead of the PC: the temporary folder moves to the
  internal disk as `bench-suite-temp-safe-to-delete-<pid>`, while results and downloads stay
  where `.bench` is.
- Before and after a run TEMP is `.bench/cache/tmp`, set by the launcher: uv keeps its empty,
  reused lock files there. Anything else found in it is a leftover.
- The folder is removed when the run ends, also after an error or Ctrl+C. After a crash or a
  power cut the next run, or `bench clean`, removes what was left: `temp-locations.json` in
  `.bench` lists every folder created elsewhere *before* it is created.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import tempfile
import webbrowser
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import psutil

from benchsuite.core.drives import DriveKind, drive_kind
from benchsuite.core.files import remove_tree, tree_size
from benchsuite.core.i18n import T, UserText, render
from benchsuite.core.paths import OUTSIDE_PREFIX, BenchPaths
from benchsuite.core.volumes import Backing, backing

ENV_TEMP = ("TEMP", "TMP", "TMPDIR")
ENV_USER_TEMP = "BENCH_USER_TEMP"  # the user's real temporary folder, for pcstate


@dataclass(frozen=True)
class Location:
    kind: DriveKind  # of the drive that holds `.bench`
    home: Path
    temp: Path
    relocated: bool  # temp is outside `.bench`
    # Folders on a volume without a physical disk (core/volumes.py): a cloud drive uploads them.
    no_disk: tuple[Path, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "home_drive": self.kind.value,
            "home": str(self.home),
            "temp": str(self.temp),
            "temp_relocated": self.relocated,
        }


def user_temp_base() -> Path:
    """Where a temporary folder may live on the internal disk. Not /tmp on Linux: it is often
    in RAM, which would fake every storage result."""
    if sys.platform == "win32":
        return Path(os.environ.get(ENV_USER_TEMP) or tempfile.gettempdir())
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def locate(paths: BenchPaths, chosen: str = "") -> Location:
    """Where this run works. `chosen` is the user's `--temp-dir` (a parent folder)."""
    kind = drive_kind(paths.root)
    cloud = backing(paths.root) is Backing.NO_DISK
    no_disk = (paths.root,) if cloud else ()
    inside = Location(kind, paths.root, paths.temp, relocated=False, no_disk=no_disk)
    name = f"{OUTSIDE_PREFIX}-{os.getpid()}"
    if chosen:
        temp = Path(chosen).expanduser().resolve() / name
        if backing(temp) is Backing.NO_DISK:
            no_disk = (*no_disk, temp)
        return replace(inside, temp=temp, relocated=True, no_disk=no_disk)
    base = user_temp_base()
    # A system that itself runs from an external disk has no better place to offer.
    elsewhere = cloud or kind is DriveKind.EXTERNAL
    if not elsewhere or drive_kind(base) is DriveKind.EXTERNAL:
        return inside
    return replace(inside, temp=base / name, relocated=True)


def notice(location: Location) -> list[UserText]:
    if location.no_disk:
        notes: list[UserText] = [T("footprint.no_disk", folder=str(f)) for f in location.no_disk]
        if location.relocated and location.temp not in location.no_disk:
            notes.append(T("footprint.no_disk_temp", temp=str(location.temp)))
        return notes
    if location.kind is DriveKind.EXTERNAL:
        home, temp = str(location.home), str(location.temp)
        if location.relocated:
            return [T("footprint.external_relocated", home=home, temp=temp)]
        return [T("footprint.external_here", home=home)]
    if location.kind is DriveKind.UNKNOWN:
        return [T("footprint.unknown_drive", home=str(location.home))]
    return []


# --- folders created outside .bench ----------------------------------------------------------


def _journal(paths: BenchPaths) -> Path:
    return paths.root / "temp-locations.json"


def outside_folders(paths: BenchPaths) -> list[Path]:
    """Recorded folders. Only our own names count: a damaged journal must never make this
    program delete something else."""
    file = _journal(paths)
    if not file.is_file():
        return []
    try:
        entries = json.loads(file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    if not isinstance(entries, list):
        return []
    return [Path(e) for e in entries if isinstance(e, str) and is_ours(Path(e))]


def is_ours(folder: Path) -> bool:
    return folder.is_absolute() and folder.name.startswith(OUTSIDE_PREFIX + "-")


def _write_journal(paths: BenchPaths, folders: list[Path]) -> None:
    file = _journal(paths)
    if not folders:
        file.unlink(missing_ok=True)
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(sorted({str(f) for f in folders}), indent=2), encoding="utf-8")


def record_outside(paths: BenchPaths, folder: Path) -> None:
    if not is_ours(folder):
        raise ValueError(f"folders outside .bench must be named {OUTSIDE_PREFIX}-*: {folder}")
    _write_journal(paths, [*outside_folders(paths), folder])


def forget_outside(paths: BenchPaths, folder: Path) -> None:
    if folder in outside_folders(paths):
        _write_journal(paths, [f for f in outside_folders(paths) if f != folder])


@contextmanager
def outside_folder(paths: BenchPaths, folder: Path) -> Iterator[Path]:
    """A fresh folder outside `.bench`, recorded before it exists and removed afterwards. If it
    cannot be removed it stays recorded, and the OSError tells the caller."""
    record_outside(paths, folder)
    remove_tree(folder)
    folder.mkdir(parents=True)
    try:
        yield folder
    finally:
        remove_tree(folder)
        forget_outside(paths, folder)


# --- cleaning --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Cleaned:
    folder: Path
    size_bytes: int
    error: str = ""


def _abandoned(folder: Path) -> bool:
    owner = folder.name.rsplit("-", 1)[-1]
    return not (owner.isdigit() and psutil.pid_exists(int(owner)))


def leftovers(paths: BenchPaths) -> list[Path]:
    """What an interrupted run left: our temporary folder in `.bench`, the recorded folders on
    other disks, and abandoned ones in this PC's temporary folder (from any copy of the tool).
    Call it holding the run lock."""
    found = [paths.temp, *outside_folders(paths)]
    # uv, which is running this command, may hold its lock files.
    found += [f for f in paths.launcher_temp.glob("*") if not f.match("uv-*.lock")]
    found += [f for f in user_temp_base().glob(f"{OUTSIDE_PREFIX}-*") if _abandoned(f)]
    return [f for f in dict.fromkeys(found) if f.exists()]


def clean(paths: BenchPaths, extra: tuple[Path, ...] = ()) -> list[Cleaned]:
    out = []
    for folder in (*leftovers(paths), *(e for e in extra if e.exists())):
        size = tree_size(folder)
        try:
            remove_tree(folder)
            out.append(Cleaned(folder, size))
        except OSError as exc:
            out.append(Cleaned(folder, size, str(exc)))
    # Folders on a disk that is not plugged in stay recorded for the next time.
    _write_journal(
        paths, [f for f in outside_folders(paths) if f.exists() or not Path(f.anchor).exists()]
    )
    return out


# --- a run's session -------------------------------------------------------------------------


def _interrupt(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


@contextmanager
def _stop_signals_clean_up() -> Iterator[None]:
    """Closing the window (Ctrl+Break on Windows) or `kill` unwinds like Ctrl+C does."""
    signals = [getattr(signal, n) for n in ("SIGTERM", "SIGBREAK", "SIGHUP") if hasattr(signal, n)]
    previous = {s: signal.signal(s, _interrupt) for s in signals}
    try:
        yield
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)


@contextmanager
def _environment(values: dict[str, str]) -> Iterator[None]:
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    tempfile.tempdir = None  # re-read the environment
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        tempfile.tempdir = None


def _temp_environment(folder: Path) -> AbstractContextManager[None]:
    folder.mkdir(parents=True, exist_ok=True)
    user_temp = os.environ.get(ENV_USER_TEMP) or tempfile.gettempdir()
    return _environment({**dict.fromkeys(ENV_TEMP, str(folder)), ENV_USER_TEMP: user_temp})


def open_for_user(file: Path) -> None:
    """Show a file in the browser. It may stay open after this command, so it gets the user's own
    temporary folder, not the one the launcher set."""
    user_temp = os.environ.get(ENV_USER_TEMP)
    names = [k for k in ENV_TEMP if k in os.environ] if user_temp else []
    with _environment(dict.fromkeys(names, user_temp or "")):
        webbrowser.open(file.as_uri())


def _prepare(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "README.txt").write_text(render(T("footprint.readme")) + "\n", encoding="utf-8")


@contextmanager
def session(
    paths: BenchPaths, location: Location, on_left: Callable[[Path, str], None]
) -> Iterator[BenchPaths]:
    """Temporary space of one run: yields the paths to use and removes everything at the end.
    `on_left(folder, error)` is told when the folder could not be removed."""
    folder = location.temp
    if location.relocated:
        record_outside(paths, folder)
    with _stop_signals_clean_up():
        try:
            remove_tree(folder)
            _prepare(folder)
            with _temp_environment(folder / "system"):
                yield replace(paths, temp_folder=folder) if location.relocated else paths
        finally:
            try:
                remove_tree(folder)
                forget_outside(paths, folder)
            except OSError as exc:
                on_left(folder, str(exc))
