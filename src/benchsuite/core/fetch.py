"""Download manager: pinned, checksummed tools and models, extracted safely into .bench/tools.

A tool is "installed" when `.bench/tools/<id>/<version>/.complete` exists; that marker is
written only after the SHA-256 matched and the extraction finished, so an interrupted download
is never used.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import stat
import tarfile
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from benchsuite import __version__
from benchsuite.core.drives import existing_parent
from benchsuite.core.files import remove_tree, tree_size
from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import Asset, BenchSkipped, ToolSpec
from benchsuite.core.paths import BenchPaths
from benchsuite.parameters.core import (
    DOWNLOAD_CHUNK_BYTES,
    DOWNLOAD_TIMEOUT_S,
    EXTRACT_MAX_BYTES,
    EXTRACT_MAX_ENTRIES,
    STAGE_FREE_MARGIN_BYTES,
)

COMPLETE_MARKER = ".complete"
log = logging.getLogger("bench.fetch")
# Entries that are data, never executed (models, source archives).
NON_EXECUTABLE_SUFFIXES = {".gguf", ".tgz", ".gz", ".zip", ".xz", ".c", ".h", ".txt"}
ProgressFn = Callable[[UserText], None]


class FetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class PendingDownload:
    tool: ToolSpec
    asset: Asset


def asset_for(tool: ToolSpec, platform_key: str) -> Asset | None:
    return tool.assets.get(platform_key) or tool.assets.get("any")


class ToolStore:
    def __init__(self, paths: BenchPaths, specs: Mapping[str, ToolSpec], platform_key: str):
        self._paths = paths
        self._specs = specs
        self._platform_key = platform_key
        # Tools are used from the internal disk when `.bench` is on an external one.
        self._stage = paths.staged_tools if paths.temp_folder is not None else None

    def spec(self, tool_id: str) -> ToolSpec:
        try:
            return self._specs[tool_id]
        except KeyError:
            raise FetchError(
                f"unknown tool {tool_id!r}: declare it in its domain's TOOLS"
            ) from None

    def folder(self, tool_id: str) -> Path:
        """`tools/<id>/<version>/<platform>`: one .bench can serve several OSes (dual boot, an
        external drive, a container) without one platform's binaries overwriting another's.
        Platform-independent assets (models, sources) live under `any` and are shared."""
        spec = self.spec(tool_id)
        key = self._platform_key if self._platform_key in spec.assets else "any"
        return self._paths.tools / spec.id / spec.version / key

    def installed(self, tool_id: str) -> bool:
        return (self.folder(tool_id) / COMPLETE_MARKER).is_file()

    def available_here(self, tool_id: str) -> bool:
        return asset_for(self.spec(tool_id), self._platform_key) is not None

    def pending(self, tool_ids: set[str]) -> list[PendingDownload]:
        out: list[PendingDownload] = []
        for tool_id in sorted(tool_ids):
            spec = self.spec(tool_id)
            asset = asset_for(spec, self._platform_key)
            if asset is not None and not self.installed(tool_id):
                out.append(PendingDownload(spec, asset))
        return out

    def path(self, tool_id: str) -> Path:
        """Path of the tool's main file; raises FetchError if it is not installed."""
        spec = self.spec(tool_id)
        asset = asset_for(spec, self._platform_key)
        if asset is None:
            raise FetchError(f"{spec.title} is not available for {self._platform_key}")
        if not self.installed(tool_id):
            raise FetchError(f"{spec.title} {spec.version} is not downloaded")
        target = self.folder(tool_id) / asset.entry if asset.entry else self.folder(tool_id)
        if not target.exists():
            raise FetchError(f"{spec.title}: expected {asset.entry!r} in {self.folder(tool_id)}")
        return self._staged(tool_id, target) if self._stage is not None else target

    def _staged(self, tool_id: str, target: Path) -> Path:
        """`target` copied next to the temporary files: a tool or archive read from a USB stick
        would make the benchmark measure the stick."""
        source = self.folder(tool_id)
        copy = (self._stage or source) / source.relative_to(self._paths.tools)
        if not (copy / COMPLETE_MARKER).is_file():
            needed = tree_size(source)
            parent = existing_parent(copy)
            if shutil.disk_usage(parent).free < needed + STAGE_FREE_MARGIN_BYTES:
                raise BenchSkipped(T("fetch.stage_no_space", mb=needed / 1e6, folder=str(parent)))
            marker = shutil.ignore_patterns(COMPLETE_MARKER)
            shutil.copytree(source, copy, ignore=marker, dirs_exist_ok=True)
            shutil.copy2(source / COMPLETE_MARKER, copy / COMPLETE_MARKER)  # last: copy complete
        return copy / target.relative_to(source)

    def install(self, tool_id: str, progress: ProgressFn) -> Path:
        if self.installed(tool_id):
            return self.path(tool_id)
        spec = self.spec(tool_id)
        asset = asset_for(spec, self._platform_key)
        if asset is None:
            raise FetchError(f"{spec.title} is not available for {self._platform_key}")
        self._paths.downloads.mkdir(parents=True, exist_ok=True)
        filename = asset.url.rsplit("/", 1)[-1].split("?", 1)[0]
        archive = self._paths.downloads / f"{spec.id}-{spec.version}-{filename}"
        if not (archive.is_file() and sha256_of(archive) == asset.sha256):
            download(
                asset.url,
                archive,
                progress,
                T("fetch.tool_version", tool=spec.title, version=spec.version),
            )
            got = sha256_of(archive)
            if got != asset.sha256:
                archive.unlink(missing_ok=True)
                raise FetchError(
                    f"checksum mismatch for {spec.title}: expected {asset.sha256}, got {got}"
                )
        folder = self.folder(tool_id)
        remove_tree(folder)
        folder.mkdir(parents=True)
        if asset.kind == "zip":
            extract_zip(archive, folder)
        elif asset.kind in ("tar.gz", "tar.xz"):
            extract_tar(archive, folder)
        elif asset.kind == "file":
            # Moved, not copied: models are gigabytes and must not be stored twice.
            shutil.move(archive, folder / (asset.entry or filename))
        else:
            raise FetchError(f"unknown asset kind {asset.kind!r} for {spec.id}")
        archive.unlink(missing_ok=True)  # keep only the installed copy
        _make_entry_executable(folder, asset)
        (folder / COMPLETE_MARKER).write_text(asset.sha256, encoding="utf-8")
        progress(T("fetch.installed", tool=spec.title, version=spec.version, folder=str(folder)))
        return self.path(tool_id)


def _make_entry_executable(folder: Path, asset: Asset) -> None:
    """zipfile drops Unix permissions: give the main program its executable bit back."""
    if os.name == "nt" or not asset.entry:
        return
    entry = folder / asset.entry
    if entry.is_file() and entry.suffix not in NON_EXECUTABLE_SUFFIXES:
        entry.chmod(entry.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(DOWNLOAD_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path, progress: ProgressFn, label: UserText) -> None:
    if not url.startswith("https://"):
        raise FetchError(f"refusing non-HTTPS download: {url}")
    part = dest.with_suffix(dest.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": f"bench-suite/{__version__}"})
    progress(T("fetch.downloading", what=label, url=url))
    log.info("download %s -> %s", url, dest)
    try:
        with (
            urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_S) as response,
            part.open("wb") as out,
        ):
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            next_report = 0.0
            while chunk := response.read(DOWNLOAD_CHUNK_BYTES):
                out.write(chunk)
                done += len(chunk)
                if total and done / total >= next_report:
                    progress(T("fetch.progress", what=label, done=done / 1e6, total=total / 1e6))
                    next_report += 0.1
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise FetchError(f"download failed for {label} ({url}): {exc}") from exc
    part.replace(dest)


def _check_member(base: Path, name: str) -> Path:
    target = (base / name).resolve()
    if not target.is_relative_to(base.resolve()):
        raise FetchError(f"archive entry escapes the target folder: {name!r}")
    return target


def extract_zip(archive: Path, dest: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        infos = zf.infolist()
        if len(infos) > EXTRACT_MAX_ENTRIES:
            raise FetchError(f"{archive.name}: too many entries ({len(infos)})")
        if sum(i.file_size for i in infos) > EXTRACT_MAX_BYTES:
            raise FetchError(f"{archive.name}: uncompressed size above the safety cap")
        for info in infos:
            _check_member(dest, info.filename)
        zf.extractall(dest)


def extract_tar(archive: Path, dest: Path) -> None:
    with tarfile.open(archive, "r:*") as tf:  # gzip or xz, detected from the content
        members = tf.getmembers()
        if len(members) > EXTRACT_MAX_ENTRIES:
            raise FetchError(f"{archive.name}: too many entries ({len(members)})")
        if sum(m.size for m in members) > EXTRACT_MAX_BYTES:
            raise FetchError(f"{archive.name}: uncompressed size above the safety cap")
        tf.extractall(dest, filter="data")  # rejects absolute paths, links outside, devices
