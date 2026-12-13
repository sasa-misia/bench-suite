"""Frame-time statistics shared by gpu.raster, gpu.sustained and gpu.frametimes (pure).

Definitions (documented in the report notes):
- average fps = frames / total time (= 1000 / mean frame time in ms);
- 1% low / 0.1% low = 1000 / 99th / 99.9th percentile frame time (CapFrameX "P1/P0.1",
  PresentMon/FrameView percentile definition), linear-interpolated percentile;
- stutter = a frame longer than STUTTER_FACTOR x the median frame time, reported per 1000
  frames so that runs of different length (and machines of different speed) compare.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from benchsuite.core.i18n import T, UserText
from benchsuite.core.model import Better, Metric
from benchsuite.core.stats import percentile
from benchsuite.parameters.gpu import LOW_01_PCT, LOW_1_PCT, MS_PER_S, STUTTER_FACTOR

PER_1K = 1000


@dataclass(frozen=True)
class FrameStats:
    frames: int
    avg_fps: float
    low1_fps: float
    low01_fps: float
    median_ms: float
    p99_ms: float
    stutters: int

    @property
    def stutters_per_1k(self) -> float:
        return self.stutters * PER_1K / self.frames


def frame_stats(frame_ms: Sequence[float]) -> FrameStats:
    if not frame_ms:
        raise ValueError("no frames")
    ordered = sorted(frame_ms)
    median = statistics.median(ordered)
    p99 = percentile(ordered, LOW_1_PCT)
    p999 = percentile(ordered, LOW_01_PCT)
    return FrameStats(
        frames=len(ordered),
        avg_fps=MS_PER_S * len(ordered) / sum(ordered),
        low1_fps=MS_PER_S / p99,
        low01_fps=MS_PER_S / p999,
        median_ms=median,
        p99_ms=p99,
        stutters=sum(1 for v in ordered if v > STUTTER_FACTOR * median),
    )


def stats_metrics(
    prefix: str, label: UserText, runs: Sequence[FrameStats], note: UserText
) -> list[Metric]:
    """Five metrics per scenario; each run of frames is one sample."""
    definition = T("gpu.frames.note.definition", factor=STUTTER_FACTOR)
    full = (
        T("gpu.frames.note.with_definition", note=note, definition=definition)
        if note
        else (definition)
    )
    return [
        Metric.of(
            f"{prefix}_avg_fps",
            T("gpu.frames.metric.avg_fps", label=label),
            "fps",
            Better.HIGHER,
            [r.avg_fps for r in runs],
            note,
        ),
        Metric.of(
            f"{prefix}_low1_fps",
            T("gpu.frames.metric.low1_fps", label=label),
            "fps",
            Better.HIGHER,
            [r.low1_fps for r in runs],
            full,
        ),
        Metric.of(
            f"{prefix}_low01_fps",
            T("gpu.frames.metric.low01_fps", label=label),
            "fps",
            Better.HIGHER,
            [r.low01_fps for r in runs],
            full,
        ),
        Metric.of(
            f"{prefix}_p99_ms",
            T("gpu.frames.metric.p99_ms", label=label),
            "ms",
            Better.LOWER,
            [r.p99_ms for r in runs],
            note,
        ),
        Metric.of(
            f"{prefix}_stutters_per_1k",
            T("gpu.frames.metric.stutters_per_1k", label=label),
            "per_1k",
            Better.LOWER,
            [r.stutters_per_1k for r in runs],
            full,
        ),
    ]


def window_fps(frame_ms: Sequence[float], window_s: float) -> list[float]:
    """Average fps of consecutive windows of `window_s` seconds (the last partial one dropped)."""
    out: list[float] = []
    acc_ms, count = 0.0, 0
    for ms in frame_ms:
        acc_ms += ms
        count += 1
        if acc_ms >= window_s * MS_PER_S:
            out.append(MS_PER_S * count / acc_ms)
            acc_ms, count = 0.0, 0
    return out


def drop_pct(frame_ms: Sequence[float], first_s: float) -> tuple[float, float, float]:
    """(fps of the first `first_s` seconds, fps of the last half, drop %) of a long run."""
    elapsed, cut = 0.0, 0
    for i, ms in enumerate(frame_ms):
        elapsed += ms
        if elapsed >= first_s * MS_PER_S:
            cut = i + 1
            break
    if cut == 0:
        raise ValueError(f"run shorter than {first_s} s")
    first = frame_ms[:cut]
    last = frame_ms[len(frame_ms) // 2 :]
    fps_first = MS_PER_S * len(first) / sum(first)
    fps_last = MS_PER_S * len(last) / sum(last)
    return fps_first, fps_last, (fps_first - fps_last) / fps_first * 100
