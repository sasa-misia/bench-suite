"""Domain `data`: pure computations, the generated dataset, and a short hardware smoke test."""

from __future__ import annotations

import math
import time
from pathlib import Path

import pytest

from benchsuite.core import registry
from benchsuite.core.model import Level
from benchsuite.core.timing import PeakRss, repeat_stages
from benchsuite.domains.data import dataframe, fft
from benchsuite.domains.data.tpch import summarize_pass
from tests.helpers import make_context


def test_domain_registered_with_expected_ids() -> None:
    reg = registry.load()
    assert reg.domain("data").order == 70
    ids = {b.id for b in reg.benchmarks if b.domain == "data"}
    assert ids == {"data.tpch", "data.dataframe", "data.ml", "data.fft"}


def test_summarize_pass_total_and_geomean() -> None:
    s = summarize_pass([0.01, 0.1, 1.0])  # 10, 100, 1000 ms
    assert s.total_s == pytest.approx(1.11)
    assert s.geomean_ms == pytest.approx(100.0)


def test_summarize_pass_rejects_empty_and_zero() -> None:
    with pytest.raises(ValueError):
        summarize_pass([])
    with pytest.raises(ValueError):
        summarize_pass([0.0, 1.0])


def test_fft_gflops_convention() -> None:
    # 5 * 1024 * log2(1024) = 51200 flop in 1 µs = 51.2 GFLOPS
    assert fft.fft_gflops(1024, 1e-6) == pytest.approx(51.2)
    assert fft.fft_gflops(4096 * 4096, 1.0) == pytest.approx(
        5 * 4096 * 4096 * math.log2(4096 * 4096) / 1e9
    )


def test_fft_gflops_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        fft.fft_gflops(1, 1.0)
    with pytest.raises(ValueError):
        fft.fft_gflops(1024, 0.0)


def test_dataframe_tables_are_deterministic() -> None:
    a_facts, a_dim = dataframe.make_tables(1000, 50, 8, seed=1)
    b_facts, _ = dataframe.make_tables(1000, 50, 8, seed=1)
    assert a_facts.shape == (1000, 6)
    assert a_dim.shape == (50, 3)
    assert a_facts.equals(b_facts)
    assert a_facts["key"].max() < 50
    assert a_facts["category"].n_unique() <= 8


def test_repeat_stages_collects_each_stage(tmp_path: Path) -> None:
    ctx = make_context(tmp_path)
    calls: list[int] = []

    def one_pass() -> dict[str, float]:
        calls.append(1)
        return {"a": float(len(calls)), "b": 1.0}

    out = repeat_stages(ctx, one_pass, runs=3, warmup=1)
    assert len(calls) == 4
    assert out == {"a": [2.0, 3.0, 4.0], "b": [1.0, 1.0, 1.0]}
    with pytest.raises(ValueError):
        repeat_stages(ctx, one_pass, runs=0)


def test_peak_rss_sees_an_allocation() -> None:
    with PeakRss(0.005) as rss:
        block = bytearray(64 * 1024 * 1024)
        block[::4096] = b"x" * len(block[::4096])  # touch every page
        time.sleep(0.1)  # several sampler periods while the block is alive
        del block
    assert rss.peak_delta_bytes > 32 * 1024 * 1024


@pytest.mark.hardware
def test_fft_runs_on_this_machine(tmp_path: Path) -> None:
    out = fft.run(make_context(tmp_path, Level.QUICK))
    keys = {m.key for m in out.metrics}
    assert keys == {"fft1d_gflops", "fft1d_time", "fft2d_gflops", "fft2d_time"}
    assert all(m.value > 0 for m in out.metrics)
