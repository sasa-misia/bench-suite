"""gpu.sustained: the gpu.raster scene at 1080p for minutes; fps drop from thermal/power limits."""

from __future__ import annotations

import time

from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import Better, Finding, Metric, Outcome, Severity
from benchsuite.domains.gpu import scene
from benchsuite.domains.gpu.adapter import open_gpu
from benchsuite.domains.gpu.frames import drop_pct, frame_stats, stats_metrics, window_fps
from benchsuite.domains.gpu.raster import FEATURES, encode_summary, scene_note, scene_workload
from benchsuite.parameters.gpu import (
    RASTER_WARMUP_FRAMES,
    RESOLUTIONS,
    S_PER_MIN,
    SUSTAINED_COOLDOWN_S,
    SUSTAINED_DROP_WARN_PCT,
    SUSTAINED_FIRST_S,
    SUSTAINED_SECONDS,
    SUSTAINED_WINDOW_S,
)


def drop_finding(first: float, last: float, drop: float, seconds: float) -> list[Finding]:
    if drop <= SUSTAINED_DROP_WARN_PCT:
        return []
    return [
        Finding(
            "gpu.sustained_throttling",
            Severity.WARNING,
            "gpu",
            T("gpu.sustained.finding.throttling.message", drop=drop),
            evidence=T(
                "gpu.sustained.finding.throttling.evidence",
                first=first,
                first_s=SUSTAINED_FIRST_S,
                last=last,
                minutes=seconds / S_PER_MIN,
                limit=SUSTAINED_DROP_WARN_PCT,
            ),
            recommendation=T("gpu.sustained.finding.throttling.recommendation"),
            source=T("gpu.sustained.finding.throttling.source", limit=SUSTAINED_DROP_WARN_PCT),
        )
    ]


def run(ctx: Context) -> Outcome:
    ctx.raw_dir.mkdir(parents=True, exist_ok=True)
    gpu = open_gpu(ctx.platform.os, features=FEATURES, choice=ctx.gpu)
    width, height = ctx.param(RESOLUTIONS)[0]
    seconds = ctx.param(SUSTAINED_SECONDS)
    ctx.progress(
        T(
            "gpu.sustained.progress.run",
            width=width,
            height=height,
            minutes=seconds / S_PER_MIN,
        )
    )
    # The benchmarks before this one heated the GPU: without a pause "the first seconds" would
    # already be the throttled speed and no drop would show.
    ctx.progress(T("gpu.sustained.progress.cooldown", seconds=SUSTAINED_COOLDOWN_S))
    time.sleep(SUSTAINED_COOLDOWN_S)
    sc = scene.build(gpu, width, height)
    scene.render(sc, 0.0, RASTER_WARMUP_FRAMES)
    rendered = scene.render(sc, seconds, 1, start=RASTER_WARMUP_FRAMES)
    times = rendered.frame_ms
    windows = window_fps(times, SUSTAINED_WINDOW_S)
    (ctx.raw_dir / "fps_windows.csv").write_text(
        "window_end_s,fps\n"
        + "\n".join(f"{(i + 1) * SUSTAINED_WINDOW_S:.0f},{f:.2f}" for i, f in enumerate(windows)),
        encoding="utf-8",
    )
    first, last, drop = drop_pct(times, SUSTAINED_FIRST_S)
    backend = gpu.info["adapter"].get("backend_type", "?")
    note = scene_note(backend, rendered.method)
    metrics = [
        Metric.of(
            "fps_first",
            T("gpu.sustained.metric.fps_first", seconds=SUSTAINED_FIRST_S),
            "fps",
            Better.HIGHER,
            first,
            note,
        ),
        Metric.of(
            "fps_last_half",
            T("gpu.sustained.metric.fps_last_half"),
            "fps",
            Better.HIGHER,
            last,
            note,
        ),
        Metric.of("drop_pct", T("gpu.sustained.metric.drop_pct"), "%", Better.INFO, drop, note),
        Metric.of(
            "window_fps",
            T("gpu.sustained.metric.window_fps", seconds=SUSTAINED_WINDOW_S),
            "fps",
            Better.HIGHER,
            windows,
            note,
            series=True,
        ),
        *stats_metrics(
            "run",
            T("gpu.sustained.label.run", minutes=seconds / S_PER_MIN, height=height),
            [frame_stats(times)],
            note,
        ),
    ]
    info = {
        **gpu.info,
        "timing_method": rendered.method,
        "encode_cpu": encode_summary([rendered]),
        "window_fps": windows,
        "workload": {
            "resolution": f"{width}x{height}",
            "seconds": seconds,
            "window_s": SUSTAINED_WINDOW_S,
            "first_s": SUSTAINED_FIRST_S,
            "cooldown_s": SUSTAINED_COOLDOWN_S,
            "warmup_frames": RASTER_WARMUP_FRAMES,
            **scene_workload(rendered.method),
        },
    }
    return Outcome(metrics=metrics, info=info, findings=drop_finding(first, last, drop, seconds))
