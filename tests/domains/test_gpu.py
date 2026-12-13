"""Tests of the gpu domain: frame statistics, PresentMon parser, shaders, scene geometry."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest

from benchsuite.core import platform
from benchsuite.core.context import Options
from benchsuite.core.i18n import Text, render
from benchsuite.core.model import BenchSkipped, Level
from benchsuite.domains.gpu import compute, frames, frametimes, presentmon, scene, sustained
from benchsuite.domains.gpu.adapter import open_gpu
from benchsuite.parameters.gpu import (
    FLOP_PER_FMA,
    FMA_CHAINS,
    FMA_ITERS,
    FMA_LANES,
    FMA_WORKGROUPS,
    WORKGROUP_SIZE,
)
from tests.helpers import make_context

SAMPLES = Path(__file__).parent / "samples"


# --- frame statistics ---------------------------------------------------------------------------


def test_frame_stats_definitions() -> None:
    times = [10.0] * 990 + [20.0] * 9 + [40.0]
    s = frames.frame_stats(times)
    assert s.frames == 1000
    assert s.avg_fps == pytest.approx(1000 * 1000 / sum(times))
    # p99 of 1000 sorted values: position 989.01 -> between 10 and 20
    assert s.p99_ms == pytest.approx(10.0 + 0.01 * 10.0)
    assert s.low1_fps == pytest.approx(1000 / s.p99_ms)
    assert s.low01_fps == pytest.approx(1000 / (20.0 + 0.001 * 20.0))
    assert s.median_ms == 10.0
    assert s.stutters == 1  # only the 40 ms frame is > 2 x 10 ms
    assert s.stutters_per_1k == pytest.approx(1.0)


def test_frame_stats_rejects_empty() -> None:
    with pytest.raises(ValueError, match="no frames"):
        frames.frame_stats([])


def test_window_fps_and_drop() -> None:
    times = [10.0] * 3000 + [12.5] * 3000  # 30 s at 100 fps, then 37.5 s at 80 fps
    assert frames.window_fps(times, 10.0)[:3] == pytest.approx([100.0] * 3)
    first, last, drop = frames.drop_pct(times, 10.0)
    assert (first, last) == pytest.approx((100.0, 80.0))
    assert drop == pytest.approx(20.0)
    (finding,) = sustained.drop_finding(first, last, drop, 300.0)
    assert finding.id == "gpu.sustained_throttling"
    assert sustained.drop_finding(100.0, 97.0, 3.0, 300.0) == []


def test_drop_is_zero_on_a_steady_run() -> None:
    first, last, drop = frames.drop_pct([10.0] * 6000, 10.0)
    assert drop == pytest.approx(0.0) and first == pytest.approx(last)


def test_drop_needs_a_long_enough_run() -> None:
    with pytest.raises(ValueError):
        frames.drop_pct([10.0] * 10, 30.0)


# --- PresentMon ------------------------------------------------------------------------------------


def test_presentmon_parser_on_sample() -> None:
    cap = presentmon.parse(SAMPLES / "presentmon_2.6.csv")
    assert cap.application == "game.exe"
    assert cap.present_mode == "Hardware: Independent Flip"  # overlay swap chain ignored
    assert cap.frame_column == "MsBetweenPresents"
    assert len(cap.frame_ms) == 199  # first row is NA
    assert max(cap.frame_ms) == 50.0
    assert cap.medians["display_latency_ms"] == 30.25
    assert cap.medians["gpu_busy_ms"] == 14.25
    assert "pc_latency_ms" not in cap.medians  # all NA: absent, never 0
    assert (cap.rows_total, cap.rows_used) == (210, 199)
    assert (cap.rows_other_chains, cap.rows_invalid) == (10, 1)


def test_presentmon_rejects_a_capture_with_too_many_dropped_rows() -> None:
    with pytest.raises(presentmon.PresentMonError) as info:
        presentmon.parse(SAMPLES / "presentmon_2.6.csv", max_dropped_pct=5.0)
    reason = info.value.args[0]
    assert isinstance(reason, Text) and reason.key == "gpu.presentmon.error.too_many_dropped"
    assert "199" in render(reason, "en")


def test_presentmon_outcome_from_sample() -> None:
    out = frametimes.outcome_from_csv(SAMPLES / "presentmon_2.6.csv", 30.0)
    by_key = {m.key: m for m in out.metrics}
    assert by_key["game_stutters_per_1k"].value == pytest.approx(1000 / 199)
    assert by_key["game_avg_fps"].value == pytest.approx(
        1000 * 199 / sum(presentmon.parse(SAMPLES / "presentmon_2.6.csv").frame_ms)
    )
    assert "display_latency_ms" in by_key
    assert out.info["rows_used"] == 199 and out.info["rows_total"] == 210
    for metric in out.metrics:
        assert render(metric.title, "en") and render(metric.title, "it")


def test_presentmon_missing_csv_is_skipped(tmp_path: Path) -> None:
    with pytest.raises(BenchSkipped):
        frametimes.outcome_from_csv(tmp_path / "none.csv", 30.0)


def test_presentmon_csv_without_frame_column(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("Application,Foo\ngame.exe,1\n", encoding="utf-8")
    with pytest.raises(presentmon.PresentMonError):
        presentmon.parse(path)


def test_process_name_gets_exe_suffix() -> None:
    assert frametimes.process_name("Cyberpunk2077") == "Cyberpunk2077.exe"
    assert frametimes.process_name("game.EXE") == "game.EXE"


def test_frametimes_skips_when_game_not_running(tmp_path: Path) -> None:
    ctx = make_context(tmp_path, Level.QUICK, Options(game_process="no-such-game-xyz"))
    with pytest.raises(BenchSkipped) as info:
        frametimes.run(ctx)
    reason = info.value.args[0]
    assert isinstance(reason, Text) and reason.key == "gpu.frametimes.skip.not_running"


# --- shaders and geometry -------------------------------------------------------------------------


def test_fma_shader_has_one_fma_per_chain_per_iteration() -> None:
    code = compute.fma_shader()
    assert len(re.findall(r"[xy]\d+ = fma\(", code)) == FMA_CHAINS
    assert compute.fma_flops_per_dispatch() == (
        FMA_WORKGROUPS * WORKGROUP_SIZE * FMA_ITERS * FMA_CHAINS * FMA_LANES * FLOP_PER_FMA
    )


def test_dispatch_grid_respects_the_dimension_limit() -> None:
    x, y = compute.grid(200_000)
    assert x <= 65_535 and x * y >= 200_000


def test_sphere_mesh() -> None:
    verts, idx = scene.sphere(4, 8)
    assert verts.shape == (5 * 9, 6)
    assert len(idx) == 4 * 8 * 6
    assert np.allclose(np.linalg.norm(verts[:, :3], axis=1), 1.0)
    assert idx.max() < len(verts)


def test_view_projection_puts_the_grid_centre_on_screen() -> None:
    m = scene.view_proj(1920, 1080).T  # back to row-major
    clip = m @ np.array([0.0, 0.0, 30.0, 1.0])
    ndc = clip[:3] / clip[3]
    assert np.all(np.abs(ndc[:2]) < 1.0) and 0.0 < ndc[2] < 1.0


# --- hardware ----------------------------------------------------------------------------------------


@pytest.mark.hardware
def test_gpu_compute_runs_here(tmp_path: Path) -> None:
    out = compute.run(make_context(tmp_path, Level.QUICK))
    assert {m.key for m in out.metrics} == {"fp32_fma_gflops", "copy_bandwidth_gbs"}


@pytest.mark.hardware
@pytest.mark.parametrize("timestamps", [True, False])
def test_scene_timing_methods_here(timestamps: bool) -> None:
    features = (scene.TIMESTAMP_FEATURE,) if timestamps else ()
    gpu = open_gpu(platform.current().os, features=features)
    sc = scene.build(gpu, 640, 360)
    run = scene.render(sc, 0.0, 40)
    assert len(run.frame_ms) >= 40 and all(t > 0 for t in run.frame_ms)
    assert run.method == (scene.METHOD_TIMESTAMP if timestamps else scene.METHOD_PACING)
