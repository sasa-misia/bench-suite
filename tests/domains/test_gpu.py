"""Tests of the gpu domain: frame statistics, PresentMon parser, shaders, scene geometry."""

from __future__ import annotations

import math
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
    FMA_RESULT_RTOL,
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
    assert len(re.findall(r"x\d+ = fma\(", code)) == FMA_CHAINS
    assert compute.fma_flops_per_dispatch() == (
        FMA_WORKGROUPS * WORKGROUP_SIZE * FMA_ITERS * FMA_CHAINS * FMA_LANES * FLOP_PER_FMA
    )


def _simulate_f32(invocations: int, iters: int) -> np.ndarray:
    """The shader's recurrence step by step in float32 (multiply, round, add, round)."""
    a = compute.fma_rates(invocations).astype(np.float32)
    b = np.float32(1.0) - a
    x = np.broadcast_to(compute.fma_starts().astype(np.float32), a.shape)
    for _ in range(iters):
        x = x * a + b
    return x.sum(axis=1, dtype=np.float32)


def test_fma_closed_form_matches_the_recurrence_within_the_tolerance() -> None:
    error = compute.relative_error(_simulate_f32(32, FMA_ITERS), compute.fma_expected(32))
    assert error < FMA_RESULT_RTOL / 10


def test_fma_check_catches_dropped_iterations_and_chains() -> None:
    expected = compute.fma_expected(32)
    assert compute.relative_error(compute.fma_expected(32, FMA_ITERS // 2), expected) > (
        FMA_RESULT_RTOL
    )
    one_chain_less = expected * (FMA_CHAINS - 1) / FMA_CHAINS
    assert compute.relative_error(one_chain_less, expected) > FMA_RESULT_RTOL


def test_fma_check_catches_merged_chains() -> None:
    """A compiler that runs one chain (the first one's rate) on the summed starts."""
    invocations = 32
    a = compute.fma_rates(invocations)[:, :1, :]
    starts = compute.fma_starts().sum(axis=0)[None, None, :]
    merged = (a**FMA_ITERS * (starts - FMA_CHAINS) + FMA_CHAINS)[:, 0, :]
    assert compute.relative_error(merged, compute.fma_expected(invocations)) > FMA_RESULT_RTOL


def test_fma_check_rejects_non_finite_values() -> None:
    got = compute.fma_expected(4)
    got[1, 2] = np.nan
    assert compute.relative_error(got, compute.fma_expected(4)) == math.inf


def test_copy_check_slices_cover_start_middle_end_inside_the_buffer() -> None:
    size = 64 * 1_000_000
    slices = compute.check_slices(size)
    assert len(slices) == 3 and slices[0][0] == 0
    assert slices[-1][0] + slices[-1][1] == size // 4


def test_copy_pattern_is_exact_and_finite() -> None:
    values = compute.copy_pattern((1 << 24) - 2, 4)
    assert values.tolist() == [(1 << 24) - 2, (1 << 24) - 1, 0, 1]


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
    assert out.info["checked"]["fma"]["relative_error"] <= FMA_RESULT_RTOL
    assert out.info["checked"]["copy"]["timing_checked"] in (True, False)
    assert not out.findings


@pytest.mark.hardware
@pytest.mark.parametrize("timestamps", [True, False])
def test_scene_timing_methods_here(timestamps: bool) -> None:
    features = (scene.TIMESTAMP_FEATURE,) if timestamps else ()
    gpu = open_gpu(platform.current().os, features=features)
    sc = scene.build(gpu, 640, 360)
    run = scene.render(sc, 0.0, 40)
    assert len(run.frame_ms) >= 40 and all(t > 0 for t in run.frame_ms)
    assert run.method == (scene.METHOD_TIMESTAMP if timestamps else scene.METHOD_PACING)


class _Queue:
    def __init__(self, data: np.ndarray) -> None:
        self.data = data

    def read_buffer(self, _buffer: object, offset: int = 0, size: int | None = None) -> bytes:
        raw = self.data.tobytes()
        return raw[offset : None if size is None else offset + size]


def _gpu_returning(data: np.ndarray) -> compute.Gpu:
    device = type("Device", (), {"queue": _Queue(data)})()
    return compute.Gpu(wgpu=np, adapter=None, device=device, info={})


def test_wrong_gpu_results_fail_instead_of_giving_a_number() -> None:
    invocations = 8
    right = compute.fma_expected(invocations).astype(np.float32)
    assert compute.check_fma(_gpu_returning(right), None, invocations) <= FMA_RESULT_RTOL
    with pytest.raises(compute.WrongResult):
        compute.check_fma(_gpu_returning(right * 2), None, invocations)
    size = 8 * 1_000_000
    copied = compute.copy_pattern(0, size // 4)
    compute.check_copy(_gpu_returning(copied), None, size)
    copied[-1] += 1
    with pytest.raises(compute.WrongResult):
        compute.check_copy(_gpu_returning(copied), None, size)
