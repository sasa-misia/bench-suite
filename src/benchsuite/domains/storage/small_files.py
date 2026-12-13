"""storage.small_files: create, stat, read and delete many small files in a folder tree.

Stands for unpacking/cloning source trees, `npm install`, sample libraries and game mods: the
cost is file-system metadata and filter drivers (antivirus, indexer, sync clients), not the
raw device speed.

fsync policy: no per-file fsync, like git, npm, tar and unzip; the write phase therefore
measures what those tools see (create + write + close through the OS cache). The read phase
re-opens every file (antivirus scan-on-open and file-system lookups are what it measures).
"""

from __future__ import annotations

import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.storage import targets
from benchsuite.parameters.storage import (
    MB,
    SMALL_FILE_MAX_KIB,
    SMALL_FILE_MIN_KIB,
    SMALL_FILE_STEP_KIB,
    SMALL_FILES_COUNT,
    SMALL_FILES_CREATE_WARN_PER_S,
    SMALL_FILES_DEPTH,
    SMALL_FILES_FANOUT,
    SMALL_FILES_RUNS,
    SMALL_FILES_SEED,
)

KIB = 1024
AREA = "storage"
PHASES = {
    "create": T("storage.small_files.metric.create"),
    "stat": T("storage.small_files.metric.stat"),
    "read": T("storage.small_files.metric.read"),
    "delete": T("storage.small_files.metric.delete"),
}


@dataclass(frozen=True)
class Plan:
    paths: tuple[Path, ...]  # relative paths
    sizes: tuple[int, ...]  # bytes

    @property
    def total_bytes(self) -> int:
        return sum(self.sizes)


def plan(count: int, seed: int = SMALL_FILES_SEED) -> Plan:
    """Deterministic file sizes (multiples of 4 KiB in [min, max]) spread over a folder tree."""
    rng = random.Random(seed)
    steps = range(SMALL_FILE_MIN_KIB, SMALL_FILE_MAX_KIB + 1, SMALL_FILE_STEP_KIB)
    sizes = tuple(rng.choice(steps) * KIB for _ in range(count))
    leaves = SMALL_FILES_FANOUT**SMALL_FILES_DEPTH
    paths = []
    for i in range(count):
        leaf = i % leaves
        parts = []
        for _ in range(SMALL_FILES_DEPTH):
            parts.append(f"d{leaf % SMALL_FILES_FANOUT}")
            leaf //= SMALL_FILES_FANOUT
        paths.append(Path(*parts) / f"f{i:06d}.bin")
    return Plan(tuple(paths), sizes)


def _timed(action: Callable[[], None], count: int) -> float:
    start = time.perf_counter()
    action()
    return count / (time.perf_counter() - start)


def one_pass(root: Path, files: Plan, payload: bytes) -> dict[str, float]:
    """One create/stat/read/delete cycle; returns files/s per phase."""
    full = [root / p for p in files.paths]
    for folder in sorted({f.parent for f in full}):
        folder.mkdir(parents=True, exist_ok=True)

    def create() -> None:
        for path, size in zip(full, files.sizes, strict=True):
            with path.open("wb") as handle:
                handle.write(payload[:size])

    def stat() -> None:
        for path in full:
            os.stat(path)

    def read() -> None:
        for path, size in zip(full, files.sizes, strict=True):
            with path.open("rb") as handle:
                if len(handle.read()) != size:
                    raise OSError(f"short read on {path}")

    def delete() -> None:
        for path in full:
            path.unlink()

    n = len(full)
    rates = {
        "create": _timed(create, n),
        "stat": _timed(stat, n),
        "read": _timed(read, n),
        "delete": _timed(delete, n),
    }
    folders = {parent for f in full for parent in f.parents if parent.is_relative_to(root)}
    for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        folder.rmdir()  # deepest first; root last (it is the shortest)
    return rates


def measure(ctx: Context, target: targets.Target) -> tuple[list[Metric], dict[str, Any]]:
    files = plan(ctx.param(SMALL_FILES_COUNT))
    targets.require_space(target, files.total_bytes)
    runs = ctx.param(SMALL_FILES_RUNS)
    payload = random.Random(SMALL_FILES_SEED).randbytes(SMALL_FILE_MAX_KIB * KIB)
    samples: dict[str, list[float]] = {key: [] for key in PHASES}
    ctx.progress(
        T(
            "storage.small_files.progress.run",
            target=target.label,
            files=len(files.paths),
            runs=runs,
        )
    )
    with targets.scratch(ctx, target, "small-files") as folder:
        one_pass(folder / "warmup", files, payload)
        for i in range(runs):
            rates = one_pass(folder / f"run{i}", files, payload)
            for key, value in rates.items():
                samples[key].append(value)
    metrics = [
        Metric.of(
            f"{target.prefix}{key}",
            title,
            "files/s",
            Better.HIGHER,
            samples[key],
        )
        for key, title in PHASES.items()
    ]
    info = {
        "target": target.label,
        "files": len(files.paths),
        "total_mb": round(files.total_bytes / MB, 1),
        "fsync": T("storage.small_files.info.fsync"),
    }
    return metrics, info


def findings_for(label: str, metrics: list[Metric]) -> list[Finding]:
    create = next((m for m in metrics if m.key.endswith("create")), None)
    if create is None or create.value >= SMALL_FILES_CREATE_WARN_PER_S:
        return []
    return [
        Finding(
            "storage.small_files_slow_create",
            Severity.WARNING,
            AREA,
            T("storage.small_files.finding.slow_create.message", target=label, rate=create.value),
            evidence=T(
                "storage.small_files.finding.slow_create.evidence",
                rates=[
                    T("storage.small_files.evidence.rate", phase=m.title, rate=m.value)
                    for m in metrics
                ],
            ),
            recommendation=T("storage.small_files.finding.slow_create.recommendation"),
            source=T(
                "storage.small_files.finding.slow_create.source",
                limit=SMALL_FILES_CREATE_WARN_PER_S,
            ),
        )
    ]


def run(ctx: Context) -> Outcome:
    done, skipped = targets.run_each(ctx, lambda t: measure(ctx, t))
    return Outcome(
        findings=[f for metrics, info in done for f in findings_for(str(info["target"]), metrics)],
        metrics=[m for metrics, _ in done for m in metrics],
        info={
            "targets": [info for _, info in done],
            "skipped_targets": skipped,
            "workload": {
                "files": ctx.param(SMALL_FILES_COUNT),
                "runs": ctx.param(SMALL_FILES_RUNS),
                "size_kib_min": SMALL_FILE_MIN_KIB,
                "size_kib_max": SMALL_FILE_MAX_KIB,
                "size_kib_step": SMALL_FILE_STEP_KIB,
                "folder_fanout": SMALL_FILES_FANOUT,
                "folder_depth": SMALL_FILES_DEPTH,
                "seed": SMALL_FILES_SEED,
            },
        },
    )
