"""storage.sustained_write: long unbuffered sequential write to find the SLC-cache cliff."""

from __future__ import annotations

import csv
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchsuite.core import native
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import BenchSkipped, Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.storage import targets
from benchsuite.parameters.storage import (
    CLIFF_BASELINE_CHUNKS,
    CLIFF_DROP_RATIO,
    CLIFF_WINDOW_CHUNKS,
    GB,
    MB,
    MIB,
    PROBE_MIN_MB_S,
    PROBE_TIMEOUT_SLACK_S,
    SUSTAINED_BLOCK_BYTES,
    SUSTAINED_BUFFER_MIB,
    SUSTAINED_CHUNK_MIB,
    SUSTAINED_MAX_S,
    SUSTAINED_MIN_GB,
    SUSTAINED_TOTAL_GB,
    SUSTAINED_WARN_MB_S,
)

AREA = "storage"


@dataclass(frozen=True)
class Curve:
    bytes_per_chunk: tuple[int, ...]
    speeds_mb_s: tuple[float, ...]
    cliff_index: int | None  # first chunk after the cache ran out; None = no drop found

    @property
    def gb_before_cliff(self) -> float | None:
        if self.cliff_index is None:
            return None
        return sum(self.bytes_per_chunk[: self.cliff_index]) / GB

    @property
    def post_cache(self) -> tuple[float, ...]:
        return () if self.cliff_index is None else self.speeds_mb_s[self.cliff_index :]


def find_cliff(
    speeds: list[float] | tuple[float, ...], baseline_n: int, window: int, ratio: float
) -> int | None:
    """Index of the first chunk of a lasting drop below `ratio` x the initial speed.

    The baseline is the median of the first `baseline_n` chunks. A drop is a window of
    `window` chunks whose median is below the limit (one slow chunk is noise, not a cliff);
    the cliff is the first chunk of that window that is itself below the limit."""
    if len(speeds) < baseline_n + window:
        return None
    limit = ratio * statistics.median(speeds[:baseline_n])
    for start in range(baseline_n, len(speeds) - window + 1):
        if statistics.median(speeds[start : start + window]) < limit:
            return next(i for i in range(start, start + window) if speeds[i] < limit)
    return None


def analyze(chunks: list[dict[str, Any]]) -> Curve:
    sizes = tuple(int(c["bytes"]) for c in chunks)
    speeds = tuple(int(c["bytes"]) / float(c["seconds"]) / MB for c in chunks)
    cliff = find_cliff(speeds, CLIFF_BASELINE_CHUNKS, CLIFF_WINDOW_CHUNKS, CLIFF_DROP_RATIO)
    return Curve(sizes, speeds, cliff)


def write_csv(path: Path, curve: Curve, chunks: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with path.open("w", newline="", encoding="utf-8") as handle:
        out = csv.writer(handle)
        out.writerow(["chunk", "gb_written_end", "seconds", "mb_s"])
        for i, (size, speed, chunk) in enumerate(
            zip(curve.bytes_per_chunk, curve.speeds_mb_s, chunks, strict=True)
        ):
            written += size
            out.writerow(
                [i + 1, f"{written / GB:.3f}", f"{float(chunk['seconds']):.4f}", f"{speed:.1f}"]
            )


def metrics_for(prefix: str, curve: Curve, average_mb_s: float) -> list[Metric]:
    out = [
        Metric.of(
            f"{prefix}first_chunk",
            T("storage.sustained_write.metric.first_chunk"),
            "MB/s",
            Better.HIGHER,
            curve.speeds_mb_s[0],
        ),
        Metric.of(
            f"{prefix}average",
            T("storage.sustained_write.metric.average"),
            "MB/s",
            Better.HIGHER,
            average_mb_s,
        ),
    ]
    if curve.cliff_index is not None:
        out.append(
            Metric.of(
                f"{prefix}post_cache",
                T("storage.sustained_write.metric.post_cache"),
                "MB/s",
                Better.HIGHER,
                list(curve.post_cache),
                note=T("storage.sustained_write.note.post_cache", chunk_mib=SUSTAINED_CHUNK_MIB),
                series=True,
            )
        )
        out.append(
            Metric.of(
                f"{prefix}cache_gb",
                T("storage.sustained_write.metric.cache_gb"),
                "GB",
                Better.HIGHER,
                curve.gb_before_cliff or 0.0,
            )
        )
    return out


def findings_for(label: str, curve: Curve, average_mb_s: float, written_gb: float) -> list[Finding]:
    after = statistics.median(curve.post_cache) if curve.post_cache else None
    speed = after if after is not None else average_mb_s
    if speed >= SUSTAINED_WARN_MB_S:
        return []
    message = (
        T(
            "storage.sustained_write.finding.slow.message_after_cache",
            target=label,
            speed=speed,
            cache_gb=curve.gb_before_cliff,
        )
        if after is not None
        else T(
            "storage.sustained_write.finding.slow.message_whole",
            target=label,
            speed=speed,
            written_gb=written_gb,
        )
    )
    return [
        Finding(
            "storage.slow_sustained_write",
            Severity.WARNING,
            AREA,
            message,
            evidence=T(
                "storage.sustained_write.finding.slow.evidence",
                first=curve.speeds_mb_s[0],
                average=average_mb_s,
            ),
            recommendation=T("storage.sustained_write.finding.slow.recommendation"),
            source=T("storage.sustained_write.finding.slow.source", limit=SUSTAINED_WARN_MB_S),
        )
    ]


def run_target(
    ctx: Context, exe: Path, target: targets.Target
) -> tuple[list[Metric], dict[str, Any], list[Finding]]:
    chunk = SUSTAINED_CHUNK_MIB * MIB
    space = targets.space(target)
    total = min(ctx.param(SUSTAINED_TOTAL_GB) * GB, space.usable) // chunk * chunk
    if total < SUSTAINED_MIN_GB * GB:
        raise BenchSkipped(
            T(
                "storage.sustained_write.skip.no_space",
                target=target.label,
                free_gb=space.free / GB,
                min_gb=SUSTAINED_MIN_GB,
            )
        )
    info = targets.volume_info(ctx, target)
    max_s = ctx.param(SUSTAINED_MAX_S)
    timeout = max_s + chunk / MB / PROBE_MIN_MB_S + PROBE_TIMEOUT_SLACK_S
    ctx.progress(
        T(
            "storage.sustained_write.progress.write",
            target=target.label,
            total_gb=total / GB,
            max_s=max_s,
        )
    )
    with targets.scratch(ctx, target, "sustained") as folder:
        data = native.run_json(
            exe,
            [
                "--file",
                str(folder / "sustained.bin"),
                "--total-bytes",
                str(total),
                "--chunk-bytes",
                str(chunk),
                "--block-bytes",
                str(SUSTAINED_BLOCK_BYTES),
                "--buffer-bytes",
                str(SUSTAINED_BUFFER_MIB * MIB),
                "--max-seconds",
                str(max_s),
            ],
            timeout_s=timeout,
            log_to=ctx.raw_dir / f"{target.prefix}storageprobe.log",
        )
    chunks: list[dict[str, Any]] = data["chunks"]
    if not chunks:
        raise RuntimeError("StorageProbe returned no chunks")
    curve = analyze(chunks)
    write_csv(ctx.raw_dir / f"{target.prefix}sustained_write_curve.csv", curve, chunks)
    written_gb = int(data["written_bytes"]) / GB
    average = int(data["written_bytes"]) / float(data["elapsed_s"]) / MB
    info.update(
        {
            "written_gb": round(written_gb, 2),
            "planned_gb": total / GB,
            "stop_reason": data["stop_reason"],
            "cache_cliff_found": curve.cliff_index is not None,
        }
    )
    if curve.cliff_index is None:
        info["notes"] = T("storage.sustained_write.info.no_cliff", written_gb=written_gb)
    return (
        metrics_for(target.prefix, curve, average),
        info,
        findings_for(target.label, curve, average, written_gb),
    )


def run(ctx: Context) -> Outcome:
    exe = native.build("StorageProbe", ctx.paths)
    done, skipped = targets.run_each(ctx, lambda t: run_target(ctx, exe, t))
    return Outcome(
        metrics=[m for metrics, _, _ in done for m in metrics],
        info={
            "targets": [info for _, info, _ in done],
            "skipped_targets": skipped,
            "method": T("storage.sustained_write.info.method"),
            # Less free space = a shorter test, which may end inside the fast cache.
            "metric_workload": {
                m.key: {"planned_gb": info["planned_gb"]} for ms, info, _ in done for m in ms
            },
            "workload": {
                "total_gb_max": ctx.param(SUSTAINED_TOTAL_GB),
                "max_s": ctx.param(SUSTAINED_MAX_S),
                "chunk_mib": SUSTAINED_CHUNK_MIB,
                "block_mib": SUSTAINED_BLOCK_BYTES // MIB,
                "buffer_mib": SUSTAINED_BUFFER_MIB,
                "queue_depth": 1,
            },
        },
        findings=[f for _, _, found in done for f in found],
    )
