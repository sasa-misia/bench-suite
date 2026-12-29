"""render.blender: the official Blender Open Data benchmark (samples per minute per scene).

The launcher downloads Blender and the scenes itself, into the OS user cache folder
(Go `os.UserCacheDir`: %LocalAppData% on Windows, $XDG_CACHE_HOME on Linux,
$HOME/Library/Caches on macOS). We point that variable at `.bench/cache/bod` so nothing lands
outside `.bench` (verified on Windows 2026-12-13). Their size is declared to the runner through
`pending_mb` (Benchmark.self_download_mb), so they are part of the single download confirmation.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from benchsuite.core import proc
from benchsuite.core.context import Context
from benchsuite.core.i18n import T
from benchsuite.core.model import (
    BenchSkipped,
    BenchUnsupported,
    Better,
    Finding,
    Level,
    Metric,
    Outcome,
    Severity,
)
from benchsuite.core.paths import BenchPaths
from benchsuite.domains.render.blender_parse import Device, best_gpu, parse_benchmark, parse_devices
from benchsuite.domains.render.tools import LAUNCHER_ID
from benchsuite.parameters.render import (
    BLENDER_DEEPEST_RELATIVE_PATH,
    BLENDER_DOWNLOAD_MB,
    BLENDER_DOWNLOAD_TIMEOUT_S,
    BLENDER_LIST_TIMEOUT_S,
    BLENDER_SCENE_TIMEOUT_S,
    BLENDER_VERSION,
    GPU_DEVICE_TYPES,
    SCENE_DOWNLOAD_MB,
    SCENES,
    WINDOWS_MAX_PATH,
)

AREA = "render"
CACHE_ENV = {"windows": "LOCALAPPDATA", "linux": "XDG_CACHE_HOME", "darwin": "HOME"}


def cache_dir(ctx: Context) -> Path:
    return _cache(ctx.paths)


def _cache(paths: BenchPaths) -> Path:
    return paths.root / "cache" / "bod"


def launcher_env(ctx: Context) -> dict[str, str]:
    env = dict(os.environ)
    folder = cache_dir(ctx)
    if ctx.platform.os == "darwin":  # os.UserCacheDir = $HOME/Library/Caches
        folder = folder / "home"
        (folder / "Library" / "Caches").mkdir(parents=True, exist_ok=True)
    env[CACHE_ENV[ctx.platform.os]] = str(folder)
    return env


def _marker(ctx: Context, item: str) -> Path:
    return _marker_in(ctx.paths, item)


def _marker_in(paths: BenchPaths, item: str) -> Path:
    return _cache(paths) / ".ready" / BLENDER_VERSION / item


def _missing(paths: BenchPaths, scenes: tuple[str, ...]) -> dict[str, float]:
    items = {"blender": BLENDER_DOWNLOAD_MB} | {s: SCENE_DOWNLOAD_MB[s] for s in scenes}
    return {k: mb for k, mb in items.items() if not _marker_in(paths, k).is_file()}


def missing_downloads(ctx: Context, scenes: tuple[str, ...]) -> dict[str, float]:
    return _missing(ctx.paths, scenes)


def pending_mb(paths: BenchPaths, level: Level) -> float:
    """MB the launcher still has to download at this level (for the runner's confirmation)."""
    return sum(_missing(paths, SCENES[level.value]).values())


def check_path_length(ctx: Context) -> None:
    if ctx.platform.os != "windows":
        return
    longest = len(str(cache_dir(ctx))) + BLENDER_DEEPEST_RELATIVE_PATH
    if longest >= WINDOWS_MAX_PATH:
        raise BenchSkipped(
            T("render.blender.skip.path_too_long", length=longest, limit=WINDOWS_MAX_PATH)
        )


def check_downloads(ctx: Context, missing: dict[str, float]) -> None:
    if missing and not ctx.downloads_approved:
        total = sum(missing.values())
        raise BenchSkipped(
            T(
                "render.blender.skip.download_not_approved",
                mb=total,
                items=list(missing),
                folder=str(cache_dir(ctx)),
            )
        )


def _launcher(ctx: Context) -> Path:
    exe = ctx.tools.path(LAUNCHER_ID)
    if not os.access(exe, os.X_OK):  # zip extraction drops the executable bit on macOS
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return exe


def _download(ctx: Context, exe: Path, missing: dict[str, float]) -> None:
    env = launcher_env(ctx)
    if "blender" in missing:
        ctx.progress(
            T(
                "render.blender.progress.download_blender",
                version=BLENDER_VERSION,
                mb=BLENDER_DOWNLOAD_MB,
            )
        )
        proc.run(
            [exe, "blender", "download", BLENDER_VERSION],
            env=env,
            timeout_s=BLENDER_DOWNLOAD_TIMEOUT_S,
            log_to=ctx.raw_dir / "download_blender.log",
        )
        _done(ctx, "blender")
    scenes = [s for s in missing if s != "blender"]
    if scenes:
        ctx.progress(T("render.blender.progress.download_scenes", scenes=scenes))
        proc.run(
            [exe, "scenes", "download", "--blender-version", BLENDER_VERSION, *scenes],
            env=env,
            timeout_s=BLENDER_DOWNLOAD_TIMEOUT_S,
            log_to=ctx.raw_dir / "download_scenes.log",
        )
        for scene in scenes:
            _done(ctx, scene)


def _done(ctx: Context, item: str) -> None:
    marker = _marker(ctx, item)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok", encoding="utf-8")


def _candidates(ctx: Context, devices: list[Device]) -> list[Device]:
    """The chosen GPU, once per compute API that sees it; without a choice, every device."""
    if ctx.gpu is None:
        return devices
    names = list(dict.fromkeys(d.name for d in devices if d.type != "CPU"))
    at = ctx.gpu.find(names)
    return [] if at is None else [d for d in devices if d.name == names[at]]


def run(ctx: Context) -> Outcome:
    scenes = ctx.param(SCENES)
    missing = missing_downloads(ctx, scenes)
    check_path_length(ctx)
    check_downloads(ctx, missing)
    exe = _launcher(ctx)
    _download(ctx, exe, missing)
    env = launcher_env(ctx)
    listing = proc.run(
        [exe, "devices", "--blender-version", BLENDER_VERSION],
        env=env,
        timeout_s=BLENDER_LIST_TIMEOUT_S,
        log_to=ctx.raw_dir / "devices.log",
    )
    devices = parse_devices(listing.stdout)
    gpu = best_gpu(_candidates(ctx, devices), GPU_DEVICE_TYPES)
    info: dict[str, object] = {
        "blender_version": BLENDER_VERSION,
        "blender_scenes": list(scenes),
        "devices": [f"{d.name} ({d.type})" for d in devices],
        "download_mb": {"blender": BLENDER_DOWNLOAD_MB} | {s: SCENE_DOWNLOAD_MB[s] for s in scenes},
        "cache": str(cache_dir(ctx)),
        "compare": T("render.blender.info.compare"),
        "workload": {"blender_version": BLENDER_VERSION, "scenes": ", ".join(scenes)},
    }
    metrics: list[Metric] = []
    if not ctx.gpu_only:
        metrics += _device_metrics(ctx, exe, env, "CPU", "", scenes, info)
    findings: list[Finding] = []
    if gpu is None:
        if ctx.gpu_only:
            raise BenchUnsupported(T("render.blender.info.no_gpu"))
        info["gpu"] = T("render.blender.info.no_gpu")
    else:
        try:
            metrics += _device_metrics(ctx, exe, env, gpu.type, gpu.name, scenes, info)
            info["gpu_tested"] = ctx.gpu.main.name if ctx.gpu else gpu.name
        except (proc.ProcessError, ValueError, KeyError) as exc:
            findings.append(
                Finding(
                    "render.blender_gpu_failed",
                    Severity.WARNING,
                    AREA,
                    T("render.blender.finding.gpu_failed.message", type=gpu.type, name=gpu.name),
                    evidence=str(exc)[-400:],
                    recommendation=T("render.blender.finding.gpu_failed.recommendation"),
                    source=T("render.blender.finding.gpu_failed.source"),
                )
            )
    return Outcome(metrics=metrics, info=info, findings=findings)


def _device_metrics(
    ctx: Context,
    exe: Path,
    env: dict[str, str],
    device_type: str,
    device_name: str,
    scenes: tuple[str, ...],
    info: dict[str, object],
) -> list[Metric]:
    prefix = "cpu" if device_type == "CPU" else "gpu"
    metrics: list[Metric] = []
    for scene in scenes:
        ctx.progress(
            T(
                "render.blender.progress.scene",
                version=BLENDER_VERSION,
                scene=scene,
                device=device_type,
            )
        )
        args: list[str | Path] = [
            exe,
            "benchmark",
            "--blender-version",
            BLENDER_VERSION,
            "--device-type",
            device_type,
            "--json",
        ]
        if device_name:
            args += ["--device-name", device_name]
        result = proc.run(
            [*args, scene],
            env=env,
            timeout_s=BLENDER_SCENE_TIMEOUT_S,
            log_to=ctx.raw_dir / f"{prefix}_{scene}.log",
        )
        for res in parse_benchmark(result.stdout):
            info[f"{prefix}_device"] = ", ".join(res.device_names) or device_type
            info["launcher"] = res.launcher
            info["script"] = res.script
            note = (
                T("render.blender.metric.note", version=res.blender_version)
                if res.render_time_s is None
                else T(
                    "render.blender.metric.note_time",
                    version=res.blender_version,
                    seconds=res.render_time_s,
                )
            )
            metrics.append(
                Metric.of(
                    f"{prefix}_{res.scene}",
                    T("render.blender.metric.scene", scene=res.scene, device=device_type),
                    "samples/min",
                    Better.HIGHER,
                    res.samples_per_minute,
                    note=note,
                )
            )
    return metrics
