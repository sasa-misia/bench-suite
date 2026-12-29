"""gpu.raster: a game-like render loop at 1080p (quick) and 1440p / 4K (standard, deep)."""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from typing import Any

from benchsuite.core.context import Context
from benchsuite.core.i18n import T, Text
from benchsuite.core.model import Outcome
from benchsuite.core.stats import percentile
from benchsuite.domains.gpu import scene
from benchsuite.domains.gpu.adapter import open_gpu
from benchsuite.domains.gpu.frames import FrameStats, frame_stats, stats_metrics
from benchsuite.parameters.gpu import (
    DRAW_CALLS,
    FRAMES_IN_FLIGHT,
    INSTANCES,
    LIGHTS,
    LOW_1_PCT,
    RASTER_MIN_FRAMES,
    RASTER_RUNS,
    RASTER_SECONDS,
    RASTER_WARMUP_FRAMES,
    RESOLUTIONS,
    STUTTER_FACTOR,
    TIMESTAMP_BATCH_FRAMES,
)

NAMES = {1080: "1080p", 1440: "1440p", 2160: "4K"}
FEATURES = (scene.TIMESTAMP_FEATURE,)
METHOD_TEXT = {
    scene.METHOD_TIMESTAMP: T("gpu.raster.method.gpu_timestamp"),
    scene.METHOD_PACING: T("gpu.raster.method.frame_pacing", in_flight=FRAMES_IN_FLIGHT),
}


def scene_note(backend: str, method: str) -> Text:
    return T(
        "gpu.raster.note.scene",
        backend=backend,
        instances=INSTANCES,
        draw_calls=DRAW_CALLS,
        lights=LIGHTS,
        method=METHOD_TEXT[method],
    )


def encode_summary(runs: Sequence[scene.RenderRun]) -> dict[str, Any]:
    """CPU time to encode and submit a frame (Python + driver), separate from the frame time."""
    encode = sorted(t for r in runs for t in r.encode_ms)
    return {
        "encode_ms_median": round(statistics.median(encode), 3),
        "encode_ms_p99": round(percentile(encode, LOW_1_PCT), 3),
    }


def scene_workload(method: str) -> dict[str, Any]:
    """The scene and how a frame is timed. GPU time per frame and frame pacing are different
    quantities under the same keys: two runs compare only with the same method."""
    return {
        "timing_method": method,
        "instances": INSTANCES,
        "draw_calls": DRAW_CALLS,
        "lights": LIGHTS,
    }


def workload(ctx: Context, method: str) -> dict[str, Any]:
    """Every parameter that defines what the metrics measure (same keys = same workload)."""
    return {
        "resolutions": ",".join(f"{w}x{h}" for w, h in ctx.param(RESOLUTIONS)),
        "seconds": ctx.param(RASTER_SECONDS),
        "min_frames": ctx.param(RASTER_MIN_FRAMES),
        "runs": ctx.param(RASTER_RUNS),
        "warmup_frames": RASTER_WARMUP_FRAMES,
        **scene_workload(method),
        "stutter_factor": STUTTER_FACTOR,
        "timestamp_batch_frames": TIMESTAMP_BATCH_FRAMES,
        "frames_in_flight": FRAMES_IN_FLIGHT,
    }


def run(ctx: Context) -> Outcome:
    ctx.raw_dir.mkdir(parents=True, exist_ok=True)
    gpu = open_gpu(ctx.platform.os, features=FEATURES, choice=ctx.gpu)
    backend = gpu.info["adapter"].get("backend_type", "?")
    seconds, min_frames = ctx.param(RASTER_SECONDS), ctx.param(RASTER_MIN_FRAMES)
    runs = ctx.param(RASTER_RUNS)
    metrics = []
    per_res: dict[str, Any] = {}
    encode: list[dict[str, Any]] = []
    methods: set[str] = set()
    for width, height in ctx.param(RESOLUTIONS):
        name = NAMES.get(height, f"{width}x{height}")
        ctx.progress(
            T(
                "gpu.raster.progress.render",
                name=name,
                runs=runs,
                seconds=seconds,
                device=str(gpu.info["adapter"].get("device")),
            )
        )
        sc = scene.build(gpu, width, height)
        scene.render(sc, 0.0, RASTER_WARMUP_FRAMES)
        renders: list[scene.RenderRun] = []
        results: list[FrameStats] = []
        for r in range(runs):
            rendered = scene.render(sc, seconds, min_frames, start=RASTER_WARMUP_FRAMES)
            (ctx.raw_dir / f"frametimes_{name}_{r + 1}.txt").write_text(
                "\n".join(f"{t:.4f}" for t in rendered.frame_ms), encoding="utf-8"
            )
            renders.append(rendered)
            results.append(frame_stats(rendered.frame_ms))
        methods.update(r.method for r in renders)
        per_res[name] = [s.__dict__ for s in results]
        encode.append({"resolution": name, **encode_summary(renders)})
        method = renders[0].method
        metrics += stats_metrics(name.lower(), name, results, scene_note(backend, method))
    info = {
        **gpu.info,
        "triangles_per_frame": INSTANCES * sc.index_count // 3,
        "timing_method": ",".join(sorted(methods)),
        "encode_cpu": encode,
        "runs": per_res,
        "workload": workload(ctx, ",".join(sorted(methods))),
    }
    return Outcome(metrics=metrics, info=info)
