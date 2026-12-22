"""Domain `render`: ffmpeg progress parsing, Blender launcher parsing, download guard."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from benchsuite.core import proc
from benchsuite.core.i18n import Text
from benchsuite.core.model import BenchSkipped, Level
from benchsuite.core.registry import load
from benchsuite.domains.render import blender, video_encode
from benchsuite.domains.render.blender_parse import best_gpu, parse_benchmark, parse_devices
from benchsuite.domains.render.ffmpeg_parse import Report, encode_rate, parse_progress
from benchsuite.domains.render.video_encode import CPU_SOURCE, ffmpeg_args, hw_candidates, workload
from benchsuite.parameters.render import (
    CPU_ENCODERS,
    GPU_DEVICE_TYPES,
    STEADY_SKIP_PCT,
    WINDOWS_MAX_PATH,
)
from tests.helpers import make_context

SAMPLES = Path(__file__).parent / "samples"


def _read(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def test_progress_qsv_sample_gives_steady_rate() -> None:
    reports = parse_progress(_read("ffmpeg_progress_h264_qsv_4k.txt"))
    assert reports[-1] == Report(240, 35.84, True)
    rate = encode_rate(reports, STEADY_SKIP_PCT, 1.0)
    assert rate is not None and rate.steady
    # from the first report past 25% of 240 frames (85 at 18.50 fps -> t = 4.595 s) to the last
    # one before the end: in the final interval the encoder only empties its queue
    last = reports[-2]
    assert rate.fps == pytest.approx((last.frame - 85) / (last.frame / last.fps - 85 / 18.50))
    short = encode_rate(reports, STEADY_SKIP_PCT, 5.0)
    assert short is not None and not short.steady  # window too short: measured again
    assert rate.fps > reports[-1].fps  # start-up excluded


def test_progress_x264_sample() -> None:
    reports = parse_progress(_read("ffmpeg_progress_libx264_1080p.txt"))
    rate = encode_rate(reports, STEADY_SKIP_PCT, 2.0)
    assert rate is not None
    assert rate.frames == 300
    assert 20 < rate.fps < 40


def test_progress_without_end_is_missing() -> None:
    text = "frame=10\nfps=5.0\nprogress=continue\n"
    assert encode_rate(parse_progress(text), STEADY_SKIP_PCT, 2.0) is None


def test_progress_short_pass_falls_back_to_average() -> None:
    text = "frame=0\nfps=0.00\nprogress=continue\nframe=10\nfps=20.00\nprogress=end\n"
    rate = encode_rate(parse_progress(text), STEADY_SKIP_PCT, 2.0)
    assert rate is not None and not rate.steady and rate.fps == 20.0


def test_ffmpeg_args_use_noisy_looped_source() -> None:
    args = ffmpeg_args(Path("ffmpeg"), CPU_SOURCE, "libx264", ("-preset", "medium"), 120)
    lavfi = args[args.index("-i") + 1]
    assert "noise=" in lavfi and "loop=loop=-1" in lavfi and "1920x1080" in lavfi
    assert args[-3:] == ["-f", "null", "-"]
    assert args[args.index("-frames:v") + 1] == "120"


def test_blender_devices_and_gpu_choice() -> None:
    devices = parse_devices(_read("blender_devices_cpu_only.txt"))
    assert [(d.name, d.type) for d in devices] == [("12th Gen Intel Core i7-1260P", "CPU")]
    assert best_gpu(devices, GPU_DEVICE_TYPES) is None
    mixed = parse_devices("CPU X\tCPU\nNVIDIA RTX\tCUDA\nNVIDIA RTX\tOPTIX\n")
    chosen = best_gpu(mixed, GPU_DEVICE_TYPES)
    assert chosen is not None and chosen.type == "OPTIX"


def test_blender_benchmark_json_sample() -> None:
    (res,) = parse_benchmark(_read("blender_benchmark_monster_cpu.json"))
    assert res.scene == "monster"
    assert res.samples_per_minute == pytest.approx(14.255813659408494)
    assert res.device_type == "CPU"
    assert res.device_names == ("12th Gen Intel Core i7-1260P",)
    assert res.blender_version == "4.5.0"
    assert res.launcher == "3.3.0"


def test_blender_downloads_need_runner_approval(tmp_path: Path) -> None:
    ctx = make_context(tmp_path, Level.DEEP)
    missing = blender.missing_downloads(ctx, ("monster",))
    assert set(missing) == {"blender", "monster"}
    assert blender.pending_mb(ctx.paths, Level.DEEP) >= sum(missing.values())
    with pytest.raises(BenchSkipped) as raised:
        blender.check_downloads(ctx, missing)  # not approved by the runner
    reason = raised.value.args[0]
    assert isinstance(reason, Text) and reason.key == "render.blender.skip.download_not_approved"
    approved = dataclasses.replace(ctx, downloads_approved=True)
    blender.check_downloads(approved, missing)  # no exception: the launcher may download


def test_blender_cache_is_inside_bench(tmp_path: Path) -> None:
    ctx = make_context(tmp_path, Level.DEEP)
    env = blender.launcher_env(ctx)
    var = blender.CACHE_ENV[ctx.platform.os]
    assert Path(env[var]).is_relative_to(ctx.paths.root)


def test_domain_registered() -> None:
    reg = load()
    ids = {b.id for b in reg.benchmarks}
    assert {"render.video_encode", "render.blender"} <= ids
    for tool in ("ffmpeg", "blender-benchmark-launcher"):
        assert all(len(a.sha256) == 64 for a in reg.tools[tool].assets.values())


def test_blender_long_path_is_skipped_on_windows(tmp_path: Path) -> None:
    deep = tmp_path / ("x" * 120)
    ctx = make_context(tmp_path, Level.DEEP, bench_root=deep)
    if ctx.platform.os != "windows":
        pytest.skip("MAX_PATH applies only to Windows")
    with pytest.raises(BenchSkipped) as raised:
        blender.check_path_length(ctx)
    reason = raised.value.args[0]
    assert isinstance(reason, Text) and reason.key == "render.blender.skip.path_too_long"
    assert reason.params["limit"] == WINDOWS_MAX_PATH


def test_hw_candidates_include_videotoolbox() -> None:
    assert hw_candidates("hevc")[-1] == "hevc_videotoolbox"
    assert "h264_nvenc" in hw_candidates("h264")


def test_workload_records_every_parameter() -> None:
    quick = workload(Level.QUICK, 120, 300)
    deep = workload(Level.DEEP, 600, 1200)
    assert quick["cpu_resolution"] == "1920x1080" and quick["gpu_resolution"] == "3840x2160"
    assert (quick["cpu_frames"], quick["gpu_frames"]) == (120, 300)
    assert "libsvtav1" not in str(quick["cpu_presets"])  # SVT-AV1 runs from standard up
    assert str(deep["cpu_presets"]).count(";") == len(CPU_ENCODERS) - 1
    assert all(isinstance(v, str | int | float) for v in deep.values())  # flat scalars


def test_progress_of_a_pass_under_one_second_is_not_steady() -> None:
    """ffmpeg 9.1 prints fps=0 until one second of encoding: recorded on a fast laptop."""
    rate = encode_rate(parse_progress(_read("ffmpeg_progress_libx264_under_1s.txt")), 25.0, 2.0)
    assert rate is not None and rate.frames == 120 and not rate.steady and rate.fps == 0


def test_a_pass_too_short_is_repeated_with_more_frames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[int] = []

    def fake_pass(*args: object) -> float:
        frames = args[5]
        assert isinstance(frames, int)
        asked.append(frames)
        if frames < 480:
            raise video_encode.PassTooShort("short")
        return 160.0

    monkeypatch.setattr(video_encode, "_one_pass", fake_pass)
    ctx = make_context(tmp_path)
    samples, used = video_encode._measure(ctx, Path("ffmpeg"), CPU_SOURCE, "libx264", (), 120)
    assert used == 480 and samples == [160.0] * len(samples) and asked[:2] == [120, 480]
    monkeypatch.setattr(
        video_encode,
        "_one_pass",
        lambda *a: (_ for _ in ()).throw(video_encode.PassTooShort("always")),
    )
    with pytest.raises(proc.ProcessError, match="no steady rate even with 7680 frames"):
        video_encode._measure(ctx, Path("ffmpeg"), CPU_SOURCE, "libx264", (), 120)
