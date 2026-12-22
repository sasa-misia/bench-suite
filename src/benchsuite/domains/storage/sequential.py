"""storage.sequential: portable large sequential write/read (Linux/macOS fallback of DiskSpd).

The OS page cache is bypassed where the platform allows it: O_DIRECT on Linux (aligned mmap
buffers), F_NOCACHE on macOS; when neither works the file is fsync'ed and evicted with
posix_fadvise(DONTNEED) on Linux. Where nothing works (other systems) the read value can come
from RAM and is marked as such in the metric note — never presented as a device speed.
"""

from __future__ import annotations

import mmap
import os
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Metric, Outcome
from benchsuite.domains.storage import targets
from benchsuite.parameters.storage import (
    MB,
    MIB,
    SEQUENTIAL_BLOCK_BYTES,
    SEQUENTIAL_FILE_MIB,
    SEQUENTIAL_RUNS,
    SMALL_FILES_SEED,
)


@dataclass(frozen=True)
class PassResult:
    write_mb_s: float
    read_mb_s: float
    write_mode: str
    read_mode: str


def _open(path: Path, flags: int) -> tuple[int, str]:
    """Open bypassing the cache when possible; returns (fd, method)."""
    direct = getattr(os, "O_DIRECT", 0)
    if direct:
        try:
            return os.open(path, flags | direct), "O_DIRECT"
        except OSError:
            pass  # file system without O_DIRECT (tmpfs, some FUSE): fall back below
    fd = os.open(path, flags | getattr(os, "O_BINARY", 0))
    if sys.platform == "darwin":
        import fcntl  # noqa: PLC0415 - POSIX-only module

        nocache = getattr(fcntl, "F_NOCACHE", None)
        if nocache is not None:
            fcntl.fcntl(fd, nocache, 1)
            return fd, "F_NOCACHE"
    return fd, "none"


def _read_block(fd: int, buf: mmap.mmap, block: int) -> int:
    readv = getattr(os, "readv", None)
    if readv is None:  # Windows: no readv, and no cache bypass anyway
        return len(os.read(fd, block))
    count: int = readv(fd, [buf])
    return count


def _evict(fd: int) -> bool:
    """Drop the file's clean pages from the page cache (Linux only)."""
    if sys.platform != "linux":
        return False
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    return True


def one_pass(path: Path, size: int, block: int) -> PassResult:
    buf = mmap.mmap(-1, block)  # page-aligned, as O_DIRECT requires
    try:
        buf.write(random.Random(SMALL_FILES_SEED).randbytes(block))
        blocks = size // block
        fd, write_mode = _open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        try:
            start = time.perf_counter()
            for _ in range(blocks):
                if os.write(fd, buf) != block:
                    raise OSError(f"short write on {path}")
            os.fsync(fd)
            write_s = time.perf_counter() - start
            if write_mode == "none" and _evict(fd):
                write_mode = "fsync+fadvise"
        finally:
            os.close(fd)
        fd, read_mode = _open(path, os.O_RDONLY)
        try:
            if read_mode == "none" and _evict(fd):
                read_mode = "fadvise DONTNEED"
            start = time.perf_counter()
            for _ in range(blocks):
                if _read_block(fd, buf, block) != block:
                    raise OSError(f"short read on {path}")
            read_s = time.perf_counter() - start
        finally:
            os.close(fd)
    finally:
        buf.close()
        path.unlink(missing_ok=True)
    total = blocks * block
    return PassResult(total / write_s / MB, total / read_s / MB, write_mode, read_mode)


def measure(ctx: Context, target: targets.Target) -> tuple[list[Metric], dict[str, Any]]:
    size = ctx.param(SEQUENTIAL_FILE_MIB) * MIB
    targets.require_space(target, size)
    runs = ctx.param(SEQUENTIAL_RUNS)
    with targets.scratch(ctx, target, "sequential") as folder:
        results = [one_pass(folder / "seq.bin", size, SEQUENTIAL_BLOCK_BYTES) for _ in range(runs)]
    read_mode = results[0].read_mode
    note = T("storage.sequential.note.no_bypass") if read_mode == "none" else ""
    metrics = [
        Metric.of(
            f"{target.prefix}write",
            T("storage.sequential.metric.write"),
            "MB/s",
            Better.HIGHER,
            [r.write_mb_s for r in results],
        ),
        Metric.of(
            f"{target.prefix}read",
            T("storage.sequential.metric.read"),
            "MB/s",
            Better.HIGHER,
            [r.read_mb_s for r in results],
            note=note,
        ),
    ]
    info = {
        "target": target.label,
        "write_cache_bypass": results[0].write_mode,
        "read_cache_bypass": read_mode,
    }
    return metrics, info


def run(ctx: Context) -> Outcome:
    done, skipped = targets.run_each(ctx, lambda t: measure(ctx, t))
    return Outcome(
        metrics=[m for metrics, _ in done for m in metrics],
        info={
            "targets": [info for _, info in done],
            "skipped_targets": skipped,
            "metric_workload": {
                m.key: {"read_cache_bypass": info["read_cache_bypass"]}
                for ms, info in done
                for m in ms
            },
            "workload": {
                "file_mib": ctx.param(SEQUENTIAL_FILE_MIB),
                "block_mib": SEQUENTIAL_BLOCK_BYTES // MIB,
                "runs": ctx.param(SEQUENTIAL_RUNS),
            },
        },
    )
